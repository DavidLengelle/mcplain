"""Tests of the PostgreSQL roles on a real database: each service reaches its own tables only, nobody but the counter reads auth"""

import os
import threading
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from helpers import altcha_settings
from sqlalchemy import create_engine, delete, func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.engine import make_url

from mcplain_api.admin_dashboard import ai_view, analyses_view, refusals_view, spend_view
from mcplain_api.analysis_gate import enqueue
from mcplain_api.credit import add_entry
from mcplain_api.db import (
    BALANCE_ALERT_ROW,
    AiAdminAlert,
    AiCall,
    Analysis,
    AnalysisToken,
    BalanceAlert,
    CreditEntry,
    QuotaUsage,
    Report,
    ReportCount,
    make_engine,
    make_sessions,
)
from mcplain_api import reports as reports_module
from mcplain_api.facteur import Facteur, FacteurSettings
from mcplain_api.migrate import MigrateSettings, prepare_umami, set_app_createdb, set_role_passwords
from mcplain_api.quota import Visitor, VisitorKind, take_slot
from mcplain_api.reports import reports_list, send_report

pytestmark = pytest.mark.postgres

ADMIN_URL_VARIABLE = "MCPLAIN_TEST_POSTGRES_URL"
ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"
TEST_PASSWORDS: dict[str, str] = {
    "mcplain_app": "test-only-app-password-0123456789",
    "mcplain_guichet": "test-only-guichet-password-0123456789",
    "mcplain_facteur": "test-only-facteur-password-0123456789",
}
DENIED = psycopg.errors.InsufficientPrivilege


@pytest.fixture(scope="module")
def database() -> Iterator[str]:
    """Create a fresh database, migrate it as its owner, give the roles their test passwords, and drop it at the end"""

    admin_url = os.environ.get(ADMIN_URL_VARIABLE)
    if not admin_url:
        pytest.skip(f"set {ADMIN_URL_VARIABLE} to the URL of a PostgreSQL owner")
    url = make_url(admin_url)
    name = "mcplain_roles_" + uuid.uuid4().hex[:12]
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    test_url = url.set(database=name).render_as_string(hide_password=False)
    try:
        config = Config(str(ALEMBIC_INI))
        config.set_main_option("sqlalchemy.url", test_url)
        config.attributes["configure_logger"] = False
        command.upgrade(config, "head")
        engine = make_engine(test_url)
        set_role_passwords(engine, TEST_PASSWORDS)
        engine.dispose()
        yield name
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def connect(database: str, role: str) -> psycopg.Connection:
    """Open an autocommit connection as one service role"""

    url = make_url(os.environ[ADMIN_URL_VARIABLE])
    return psycopg.connect(
        host=url.host, port=url.port or 5432, dbname=database, user=role, password=TEST_PASSWORDS[role], autocommit=True
    )


def denied(connection: psycopg.Connection, statement: str) -> bool:
    """Tell whether PostgreSQL refuses a statement for lack of rights"""

    try:
        connection.execute(statement)
    except DENIED:
        return True
    return False


def test_no_service_role_is_powerful(database: str) -> None:
    """None of the three roles is superuser, may create roles or bypass row security"""

    with connect(database, "mcplain_app") as connection:
        rows = connection.execute(
            "SELECT rolname, rolsuper, rolcreaterole, rolbypassrls FROM pg_roles WHERE rolname LIKE 'mcplain\\_%'"
        ).fetchall()
    assert {row[0] for row in rows} == set(TEST_PASSWORDS)
    assert all(row[1:] == (False, False, False) for row in rows)


def app_may_create_databases(database: str) -> bool:
    """Return whether the app role holds CREATEDB, read as that role"""

    with connect(database, "mcplain_app") as connection:
        return connection.execute("SELECT rolcreatedb FROM pg_roles WHERE rolname = current_user").fetchone()[0]


def test_migrate_takes_createdb_from_the_app_role_unless_told(database: str) -> None:
    """Without MCPLAIN_APP_CREATEDB the app role loses CREATEDB, as in production; the development stack gives it back"""

    admin_url = make_url(os.environ[ADMIN_URL_VARIABLE]).set(database=database).render_as_string(hide_password=False)
    engine = make_engine(admin_url)
    try:
        settings = MigrateSettings(
            database_url=admin_url,
            app_password=TEST_PASSWORDS["mcplain_app"],
            guichet_password=TEST_PASSWORDS["mcplain_guichet"],
            facteur_password=TEST_PASSWORDS["mcplain_facteur"],
            umami_password="test-only-umami-password-0123456789",
        )
        assert settings.app_createdb is False
        set_app_createdb(engine, settings.app_createdb)
        assert app_may_create_databases(database) is False
        with connect(database, "mcplain_app") as connection:
            assert denied(connection, 'CREATE DATABASE "mcplain_never_created"')
    finally:
        set_app_createdb(engine, True)
        engine.dispose()
    assert app_may_create_databases(database) is True


def test_the_app_role_never_reads_the_accounts_nor_the_outbox(database: str) -> None:
    """The API, the dispatcher and the writer reach their tables, never the schema auth nor the links of the outbox"""

    with connect(database, "mcplain_app") as connection:
        assert connection.execute("SELECT count(*) FROM analyses").fetchone() == (0,)
        connection.execute("INSERT INTO ip_salts (day, salt, created_at) VALUES ('2026-11-10', 'aa', now())")
        connection.execute("UPDATE ai_admin_alerts SET emailed_at = now()")
        assert denied(connection, 'SELECT * FROM auth."user"')
        assert denied(connection, 'SELECT * FROM auth."account"')
        assert denied(connection, 'SELECT * FROM auth."twoFactor"')
        assert denied(connection, "SELECT * FROM mail_outbox")
        assert denied(connection, "INSERT INTO mail_outbox (id, kind, lang, recipient, link, created_at) VALUES (gen_random_uuid(), 'verify_email', 'en', 'a@example.com', 'http://x', now())")
        assert denied(connection, "CREATE TABLE auth.intruder (id int)")
        assert denied(connection, "SELECT * FROM alembic_version")


def test_the_counter_reads_its_schema_and_only_writes_the_outbox(database: str) -> None:
    """The counter owns auth, adds rows to the outbox, and reads nothing else of public"""

    with connect(database, "mcplain_guichet") as connection:
        assert connection.execute("SHOW search_path").fetchone() == ("auth",)
        connection.execute(
            'INSERT INTO "user" (id, name, email, "emailVerified", "createdAt", "updatedAt") VALUES (\'u1\', \'\', \'a@example.com\', true, now(), now())'
        )
        assert connection.execute('SELECT role FROM "user"').fetchone() == ("user",)
        connection.execute('INSERT INTO "twoFactor" (id, secret, "backupCodes", "userId") VALUES (\'t1\', \'s\', \'b\', \'u1\')')
        assert connection.execute('SELECT "twoFactorEnabled" FROM "user"').fetchone() == (False,)
        connection.execute(
            "INSERT INTO public.mail_outbox (id, kind, lang, recipient, link, created_at) VALUES (gen_random_uuid(), 'verify_email', 'fr', 'a@example.com', 'http://localhost:3000/x', now())"
        )
        assert denied(connection, "SELECT * FROM public.mail_outbox")
        assert denied(connection, "DELETE FROM public.mail_outbox")
        assert denied(connection, "SELECT * FROM public.analyses")
        assert denied(connection, "SELECT * FROM public.ai_admin_alerts")
        assert denied(connection, "SELECT * FROM public.ip_salts")


def test_the_role_column_accepts_user_admin_and_bench_only(database: str) -> None:
    """A role other than user, admin or bench is refused by the database itself"""

    with connect(database, "mcplain_guichet") as connection:
        connection.execute(
            'INSERT INTO "user" (id, name, email, "emailVerified", role) VALUES (\'u3\', \'\', \'c@example.com\', true, \'bench\')'
        )
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute(
                'INSERT INTO "user" (id, name, email, "emailVerified", role) VALUES (\'u2\', \'\', \'b@example.com\', true, \'root\')'
            )


def test_the_postman_reads_and_deletes_the_outbox_and_marks_the_alerts(database: str) -> None:
    """The postman reads and deletes mail_outbox, reads the alerts and only sets emailed_at"""

    with connect(database, "mcplain_facteur") as connection:
        assert connection.execute("SELECT count(*) FROM mail_outbox").fetchone() is not None
        connection.execute("DELETE FROM mail_outbox")
        connection.execute("SELECT id, code, created_at FROM ai_admin_alerts")
        connection.execute("UPDATE ai_admin_alerts SET emailed_at = now()")
        assert denied(connection, "UPDATE ai_admin_alerts SET code = 'x'")
        assert denied(connection, "INSERT INTO mail_outbox (id, kind, lang, recipient, link, created_at) VALUES (gen_random_uuid(), 'verify_email', 'en', 'a@example.com', 'http://x', now())")
        assert denied(connection, "SELECT * FROM analyses")
        assert denied(connection, "SELECT * FROM ai_texts")
        assert denied(connection, 'SELECT * FROM auth."user"')


def test_the_app_role_keeps_the_quotas_and_the_counter_never_reads_them(database: str) -> None:
    """The API writes the quotas, the tokens, the burst counts and the history; the counter reads none of them"""

    with connect(database, "mcplain_app") as connection:
        for table in ("quota_usage", "analysis_tokens", "burst_counts", "quota_refusals", "user_history"):
            assert connection.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
    with connect(database, "mcplain_guichet") as connection:
        for table in ("quota_usage", "analysis_tokens", "burst_counts", "quota_refusals", "user_history"):
            assert denied(connection, f"SELECT * FROM public.{table}")


def test_take_token_is_atomic_on_postgresql(database: str) -> None:
    """Five simultaneous requests with three tokens left give exactly three counted analyses, as the API role"""

    url = make_url(os.environ[ADMIN_URL_VARIABLE]).set(
        database=database, username="mcplain_app", password=TEST_PASSWORDS["mcplain_app"]
    )
    engine = make_engine(url.render_as_string(hide_password=False))
    sessions = make_sessions(engine)
    settings = altcha_settings(max_queued=100)
    visitor = Visitor(VisitorKind.ANONYMOUS, "ip:" + "e" * 64, None)
    barrier = threading.Barrier(5)
    created: list[bool] = []
    errors: list[BaseException] = []

    def ask() -> None:
        """Wait for the others, then ask for an analysis"""

        try:
            barrier.wait()
            created.append(enqueue(sessions, settings, visitor, "uvx mcp-server-fetch", None, datetime.now(UTC)).cache_only)
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=ask) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    try:
        assert errors == []
        assert sorted(created) == [False, False, False, True, True]
        with sessions() as session:
            assert session.scalar(select(QuotaUsage.count).where(QuotaUsage.subject == visitor.subject)) == 3
            assert session.scalar(select(func.count()).select_from(AnalysisToken).where(AnalysisToken.subject == visitor.subject)) == 3
    finally:
        engine.dispose()


def app_engine(database: str) -> Engine:
    """Return an engine connected as the role of the API"""

    url = make_url(os.environ[ADMIN_URL_VARIABLE]).set(
        database=database, username="mcplain_app", password=TEST_PASSWORDS["mcplain_app"]
    )
    return make_engine(url.render_as_string(hide_password=False))


def test_the_dials_read_postgresql_as_the_app_role(database: str) -> None:
    """The JSON paths of the dials work on JSONB, and the role of the API reads every table they need"""

    engine = app_engine(database)
    sessions = make_sessions(engine)
    now = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    created = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    stored = {
        "status": "unsupported_language",
        "language": "go",
        "verdict": {"color": "gray", "gray_case": "unsupported_language"},
        "source": {"kind": "github", "name": "owner/server"},
    }
    failed = {"verdict": {"color": "gray", "gray_case": "error"}, "error": {"code": "fetch.npm_not_found"}}
    try:
        with sessions.begin() as session:
            session.add(Analysis(input_raw="x", state="done", result=stored, created_at=created, finished_at=created))
            session.add(Analysis(input_raw="y", state="failed", error_code="fetch_error", result=failed, created_at=created))
            session.add(AiCall(text_id=uuid.uuid4(), kind="notice", lang="fr", outcome="answered", reject_reason="encoding", cost_usd=0.25, created_at=created))
        with sessions() as session:
            analyses = analyses_view(session, now, 7)
            spend = spend_view(session, altcha_settings(), now, 7)
            ai = ai_view(session, now, 7)
            refusals = refusals_view(session, now, 7)
        assert analyses["languages"] == [{"code": "go", "count": 1}]
        assert analyses["top"][0]["name"] == "owner/server"
        assert analyses["failures"] == [{"code": "fetch.npm_not_found", "count": 1, "refund": "keep"}]
        assert analyses["colors"]["gray"] == 2
        assert spend["today_usd"] == 0.25
        assert ai["encoding"]["rate"] == 1.0
        assert refusals["totals"]["signup_limit"] == 0
    finally:
        with sessions.begin() as session:
            session.execute(delete(Analysis))
            session.execute(delete(AiCall))
        engine.dispose()


def test_the_postman_reads_only_what_the_balance_needs(database: str) -> None:
    """The postman reads the date and the cost of the calls, the ledger, and only sets sent_at of the balance alert"""

    with connect(database, "mcplain_facteur") as connection:
        connection.execute("SELECT created_at, cost_usd FROM ai_calls")
        connection.execute("SELECT id, kind, amount_usd, note, created_at FROM credit_entries")
        connection.execute("SELECT id, sent_at FROM balance_alert")
        connection.execute("UPDATE balance_alert SET sent_at = NULL")
        assert denied(connection, "SELECT request_id FROM ai_calls")
        assert denied(connection, "SELECT * FROM ai_calls")
        assert denied(connection, "INSERT INTO credit_entries (id, kind, amount_usd, created_at) VALUES (gen_random_uuid(), 'top_up', 1, now())")
        assert denied(connection, "DELETE FROM credit_entries")
        assert denied(connection, "UPDATE balance_alert SET id = 2")
        assert denied(connection, "INSERT INTO balance_alert (id) VALUES (2)")
        assert denied(connection, "DELETE FROM balance_alert")
        assert denied(connection, "SELECT * FROM admin_actions")
        assert denied(connection, "SELECT * FROM ai_texts")


def test_the_postman_mails_the_low_balance_with_its_own_role(database: str) -> None:
    """A real round of the postman as mcplain_facteur: the statement written by the API, one mail, the state marked sent"""

    app = app_engine(database)
    url = make_url(os.environ[ADMIN_URL_VARIABLE]).set(
        database=database, username="mcplain_facteur", password=TEST_PASSWORDS["mcplain_facteur"]
    )
    postman_engine = make_engine(url.render_as_string(hide_password=False))
    sent: list[EmailMessage] = []
    now = datetime.now(UTC)
    try:
        with make_sessions(app).begin() as session:
            add_entry(session, "statement", 0.5, None, now, 2.0)
        settings = FacteurSettings(_env_file=None, database_url="sqlite://", admin_email="admin@example.com")
        postman = Facteur(settings, make_sessions(postman_engine), sender=lambda settings, message: sent.append(message))
        postman.watch_balance(now)
        postman.watch_balance(now + timedelta(minutes=5))
        assert len(sent) == 1
        with make_sessions(app)() as session:
            assert session.get(BalanceAlert, BALANCE_ALERT_ROW).sent_at is not None
    finally:
        with make_sessions(app).begin() as session:
            session.execute(delete(CreditEntry))
            session.get(BalanceAlert, BALANCE_ALERT_ROW).sent_at = None
        app.dispose()
        postman_engine.dispose()


def test_the_postman_erases_old_comments_and_never_reads_one(database: str) -> None:
    """The postman may empty the comment of a report closed long ago, but never read a comment nor anything else"""

    url = make_url(os.environ[ADMIN_URL_VARIABLE]).set(database=database)
    app_url = url.set(username="mcplain_app", password=TEST_PASSWORDS["mcplain_app"]).render_as_string(hide_password=False)
    postman_url = url.set(username="mcplain_facteur", password=TEST_PASSWORDS["mcplain_facteur"]).render_as_string(hide_password=False)
    now = datetime.now(UTC)
    app_engine = make_engine(app_url)
    with make_sessions(app_engine).begin() as session:
        analysis = Analysis(id=uuid.uuid4(), input_raw="uvx demo", state="done", result={"verdict": {"color": "green"}}, created_at=now)
        session.add(analysis)
        session.flush()
        session.add(
            Report(
                analysis_id=analysis.id,
                kind="author_error",
                status="handled",
                comment="old comment",
                reporter_kind="account",
                reporter_user_id="someone",
                created_at=now - timedelta(days=120),
                closed_at=now - timedelta(days=100),
            )
        )
    postman_engine = make_engine(postman_url)
    facteur = Facteur(FacteurSettings(database_url=postman_url), make_sessions(postman_engine), sender=lambda settings, message: None)
    facteur.erase_comments(now)
    postman_engine.dispose()
    with make_sessions(app_engine)() as session:
        row = session.scalars(select(Report)).one()
    app_engine.dispose()
    assert (row.comment, row.kind, row.status, row.reporter_user_id) == (None, "author_error", "handled", "someone")
    assert row.comment_erased_at is not None
    with connect(database, "mcplain_facteur") as connection:
        assert denied(connection, "SELECT comment FROM reports")
        assert denied(connection, "SELECT reporter_user_id FROM reports")
        assert denied(connection, "SELECT * FROM reports")
        assert denied(connection, "UPDATE reports SET status = 'new'")
        assert denied(connection, "DELETE FROM reports")
        assert denied(connection, "SELECT * FROM report_counts")
        assert denied(connection, "SELECT * FROM report_marks")
    with connect(database, "mcplain_guichet") as connection:
        assert denied(connection, "SELECT * FROM public.reports")


def test_the_report_slots_are_atomic_on_postgresql(database: str) -> None:
    """Twenty reports at the same instant of one network take ten slots, never more"""

    url = make_url(os.environ[ADMIN_URL_VARIABLE]).set(database=database)
    app_url = url.set(username="mcplain_app", password=TEST_PASSWORDS["mcplain_app"]).render_as_string(hide_password=False)
    engine = make_engine(app_url)
    sessions = make_sessions(engine)
    day = datetime.now(UTC).date()
    subject = "ip:" + uuid.uuid4().hex
    results: list[bool] = []
    barrier = threading.Barrier(20)

    def take() -> None:
        """Take one slot after every thread is ready"""

        barrier.wait()
        with sessions.begin() as session:
            results.append(take_slot(session, ReportCount, day, subject, "anonymous", 10))

    threads = [threading.Thread(target=take) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    with sessions() as session:
        count = session.scalar(select(ReportCount.count).where(ReportCount.subject == subject))
    engine.dispose()
    assert results.count(True) == 10
    assert count == 10


def test_a_report_goes_through_postgresql_as_the_app_role(database: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Kept once, the duplicate refused by its savepoint, the full box refused with its alert, the list read back"""

    monkeypatch.setattr(reports_module, "accept_solution", lambda session, settings, text, moment: True)
    url = make_url(os.environ[ADMIN_URL_VARIABLE]).set(database=database)
    app_url = url.set(username="mcplain_app", password=TEST_PASSWORDS["mcplain_app"]).render_as_string(hide_password=False)
    engine = make_engine(app_url)
    sessions = make_sessions(engine)
    settings = altcha_settings(database_url=app_url, reports_global_per_day=1)
    now = datetime.now(UTC)
    with sessions.begin() as session:
        analysis = Analysis(id=uuid.uuid4(), input_raw="uvx demo", state="done", result={"verdict": {"color": "orange"}}, created_at=now)
        other = Analysis(id=uuid.uuid4(), input_raw="uvx other", state="done", result={"verdict": {"color": "red"}}, created_at=now)
        session.add_all([analysis, other])
    with sessions.begin() as session:
        session.execute(delete(ReportCount))
    outcomes = [
        send_report(sessions, settings, None, "203.0.113.5", "x", analysis.id, "false_alarm", "a\u0000b", now).value,
        send_report(sessions, settings, None, "203.0.113.5", "x", analysis.id, "false_alarm", None, now).value,
        send_report(sessions, settings, None, "198.51.100.7", "x", other.id, "false_alarm", None, now).value,
    ]
    with sessions.begin() as session:
        listed = reports_list(session, now, None, None)
        codes = session.scalars(select(AiAdminAlert.code)).all()
    engine.dispose()
    assert outcomes == ["sent", "report_duplicate", "report_global"]
    assert [(item["color"], item["comment"]) for item in listed["reports"] if item["analysis_id"] == str(analysis.id)] == [("orange", "ab")]
    assert "report_box_full" in codes


TEST_UMAMI_PASSWORD = "test-only-umami-password-0123456789"


@pytest.fixture(scope="module")
def umami(database: str) -> Iterator[tuple[str, str]]:
    """Prepare a role and a database of Umami with unique names, twice to show it changes nothing, and remove them at the end"""

    suffix = uuid.uuid4().hex[:12]
    role = "umami_" + suffix
    name = "umami_" + suffix
    owner = make_engine(make_url(os.environ[ADMIN_URL_VARIABLE]).set(database=database).render_as_string(hide_password=False))
    try:
        prepare_umami(owner, "first-test-only-password-0123456789", role, name)
        prepare_umami(owner, TEST_UMAMI_PASSWORD, role, name)
        yield role, name
    finally:
        with owner.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
            connection.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
        owner.dispose()


def connects(database: str, role: str, password: str) -> bool:
    """Tell whether a role may open a connection to a database"""

    url = make_url(os.environ[ADMIN_URL_VARIABLE])
    try:
        with psycopg.connect(host=url.host, port=url.port or 5432, dbname=database, user=role, password=password):
            return True
    except psycopg.OperationalError as error:
        assert "permission denied" in str(error)
        return False


def test_the_role_of_umami_never_connects_to_mcplain(database: str, umami: tuple[str, str]) -> None:
    """The role of Umami opens its own database only, owns it, and holds no power"""

    role, name = umami
    assert not connects(database, role, TEST_UMAMI_PASSWORD)
    assert connects(name, role, TEST_UMAMI_PASSWORD)
    url = make_url(os.environ[ADMIN_URL_VARIABLE])
    with psycopg.connect(host=url.host, port=url.port or 5432, dbname=name, user=role, password=TEST_UMAMI_PASSWORD, autocommit=True) as connection:
        connection.execute("CREATE TABLE umami_owns_its_base (id integer)")
        flags = connection.execute(
            "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls FROM pg_roles WHERE rolname = current_user"
        ).fetchone()
    assert flags == (False, False, False, False, False)


def test_no_role_of_mcplain_connects_to_umami(database: str, umami: tuple[str, str]) -> None:
    """The three service roles reach the database of MCPlain, never the one of Umami"""

    _, name = umami
    for role, password in TEST_PASSWORDS.items():
        assert connects(database, role, password), role
        assert not connects(name, role, password), role
