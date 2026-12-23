# Le banc d'essai de MCPlain

Ce guide explique le banc d'essai à quelqu'un qui débute. Les phrases sont courtes.

## 1. À quoi sert le banc ?

Les tests du moteur utilisent de petits serveurs écrits pour l'occasion (les fixtures). Ils disent si une règle
marche. Ils ne disent pas comment MCPlain se débrouille sur les vrais serveurs MCP que les gens installent.

Le banc, c'est un contrôle sur la route, après les essais au garage. Il prend une liste d'environ 50 vrais
serveurs MCP, les fait analyser par la vraie pile (API, chef d'atelier, atelier), et note :

- la couleur de chaque serveur (vert, orange, rouge, gris) ;
- pour un gris, sa cause (`gray_case`) ;
- les règles déclenchées, la version analysée, la durée ;
- à part, les échecs réseau : une panne de npm ou de PyPI n'est pas un gris du moteur.

Il calcule ensuite le **pourcentage de verdicts clairs** : la part des serveurs analysables qui reçoivent vert,
orange ou rouge. Un serveur est analysable s'il n'a pas eu d'échec à part et s'il est écrit dans un langage que
MCPlain lit (le serveur Go témoin n'est donc pas compté). Plus ce pourcentage monte, moins MCPlain dit « je ne
sais pas ».

Règle d'or : on ne monte jamais ce pourcentage en inventant un vert. Une correction du moteur ne fait passer un
gris au vert que si tout le code a vraiment été lu et suivi.

## 2. Les fichiers

| Fichier | Rôle |
| --- | --- |
| `bench/servers.toml` | La liste des serveurs, avec les critères écrits en tête. |
| `bench/bench.py` | Le script : `run` (lance le banc), `summary` (résumé d'un fichier), `compare` (deux mesures côte à côte), `baseline` (écrit la référence). |
| `bench/baseline.json` | La couleur de référence de chaque serveur. |
| `bench/results/*.md` | Les résumés gardés dans git. |
| `bench/results/*.json` | Les résultats complets. **Pas dans git** (voir la partie 7). |
| `bench/tests/test_bench.py` | Les tests du script, avec une API simulée (respx). |
| `.github/workflows/bench.yml` | Le banc chaque lundi en CI. |

## 3. Les critères de la liste

Ils sont écrits en tête de `bench/servers.toml`. En résumé :

1. Les serveurs de référence de `modelcontextprotocol/servers` encore publiés sur npm ou PyPI (fetch,
   filesystem, git, memory, sequential-thinking, time, everything), plus quelques serveurs archivés encore
   très téléchargés.
2. Des serveurs officiels d'éditeurs connus (Notion, Microsoft, Google, Sentry, Supabase, MongoDB, Stripe, AWS,
   Pydantic...).
3. Les paquets MCP les plus téléchargés : sur npm, la recherche du registre triée par popularité et les
   téléchargements de la semaine finie le 28 octobre 2026 ; sur PyPI, le classement mensuel public
   `hugovk/top-pypi-packages` du 1er octobre 2026.
4. Environ 60 % de JavaScript ou TypeScript (31 serveurs) et 40 % de Python (20 serveurs).
5. Trois témoins dont on connaît la réponse : un serveur Go (gris, langage non pris en charge), et les deux
   références du moteur, `uvx mcp-server-fetch` et `npx -y @modelcontextprotocol/server-filesystem` (orange).
6. Des entrées `npx` ou `uvx` plutôt que des liens GitHub : sans jeton, l'API GitHub n'accepte que 60 appels par
   heure.

Le banc analyse toujours la **dernière** version de chaque serveur : aucune version n'est figée dans la liste.

## 4. Lancer le banc en local

Le banc passe par la vraie pile, jamais par une analyse directe sur ta machine : le code analysé ne s'ouvre que
dans l'atelier.

1. Lance la pile, depuis la racine du dépôt :

   ```bash
   docker compose build atelier
   ```

   ```bash
   docker compose up -d --build
   ```

2. Une fois pour toutes (séance 9b), crée le compte du banc : `scripts/init-secrets.sh` ajoute son adresse et son mot de passe
   à `.env` (`MCPLAIN_BENCH_EMAIL`, `MCPLAIN_BENCH_PASSWORD`, et `MCPLAIN_ALLOW_BENCH_ROLE=true`), puis, la pile lancée :

   ```bash
   scripts/make-bench-account.sh
   ```

   Ce compte a le rôle `bench` : ni quota ni anti-rafale, mais ALTCHA à chaque demande (`docs/accounts.fr.md`, section 18).

3. Lance le banc, depuis `bench/` :

   ```bash
   uv run python bench.py run
   ```

   Il se connecte avec le compte du banc par le site (`http://localhost:<MCPLAIN_WEB_PORT>`), puis demande chaque analyse avec
   une solution ALTCHA neuve. Sans compte, il s'arrête et dit quoi lancer.

   Il affiche une ligne par serveur, puis le résumé. Les résultats complets vont dans
   `bench/results/<date>-engine-<version>.json`. Compte quelques minutes : deux analyses tournent en même temps,
   comme `MCPLAIN_MAX_PARALLEL`.

4. Pour garder le résumé dans git (les noms des serveurs rouges y sont cachés) :

   ```bash
   uv run python bench.py summary results/2026-10-29-engine-0.3.0.json > results/2026-10-29-engine-0.3.0.md
   ```

5. Pour comparer deux mesures :

   ```bash
   uv run python bench.py compare results/2026-10-29-engine-0.2.1.json results/2026-10-29-engine-0.3.0.json
   ```

Options utiles de `run` : `--only fetch,time` (quelques serveurs seulement), `--site http://localhost:3010`,
`--check` (code de sortie 1 si une couleur change ou si un témoin se trompe).

Les tests du script, sans réseau ni pile :

```bash
uv run pytest
```

## 5. Le banc en CI : chaque semaine et à chaque changement

Le workflow `.github/workflows/bench.yml` tourne chaque lundi à 05:17 UTC, à la main, et tout seul (séance du
12 novembre 2026) à chaque push sur `main` et à chaque pull request qui touche une pièce dont il dépend : `engine/`, `bench/`,
`api/` (migrations comprises), `auth/`, `web/` (le banc passe par le site), `docker/`, `.dockerignore`, `compose.yaml`,
`scripts/make-bench-account.sh` et `bench.yml` lui-même. Pourquoi : en séance 9a, le banc a été cassé sans que personne le
voie, car il ne tournait que le lundi. Un seul banc à la fois par branche : un nouveau push annule le banc encore en cours
(`concurrency`). Le test `bench/tests/test_workflow.py` vérifie ce filtre, et que chaque script lancé par le workflow y est.

Avant de pousser un changement de ces chemins, lance le banc en local avec la même commande que la CI (règle de `CLAUDE.md`),
et ne pousse que s'il est vert :

```bash
uv run --locked python bench.py run --check --mask-red --output results/local.json
```

« Comme en CI » veut dire **la même commande**, sur ta pile, avec **ton** compte du banc : celui que `scripts/init-secrets.sh` a mis
dans ton `.env` (`bench-xxxxxxxx@bench.mcplain.invalid`, avec un mot de passe tiré au hasard). Jamais l'adresse
`bench@bench.mcplain.invalid` ni le mot de passe « test-only » écrits dans `bench.yml` : ces valeurs sont publiques, elles ne vivent
que dans la pile jetable de GitHub Actions. Le 12 novembre 2026, un compte a été créé par erreur sur la pile locale avec ces
valeurs ; il est resté en base jusqu'à la séance 9c-1, qui l'a supprimé par le chemin normal. Depuis, `make-bench-account.sh`
refuse ces valeurs hors de GitHub Actions (adresse de la CI, ou mot de passe qui contient `test-only`), avant tout appel à la pile ;
`bench/tests/test_bench_account_script.py` le vérifie.

En CI, le workflow construit les
images, lance la pile avec docker compose (API, chef d'atelier, guichet et site, avec des secrets « test only » écrits en dur),
crée le compte du banc avec `scripts/make-bench-account.sh`, puis lance le banc par le site sur les dernières versions des serveurs
de la liste.

- Le résumé (compteurs, pourcentage de verdicts clairs, serveurs dont la couleur ou la version a changé) est
  dans la page du run, onglet « Summary ».
- Les résultats complets sont dans l'artefact `bench-results`, gardé 30 jours.
- Le workflow **échoue** si la couleur d'un serveur change par rapport à `bench/baseline.json`, si un témoin
  n'a pas sa couleur attendue, ou si un vrai paquet est rouge. GitHub t'envoie alors un e-mail : c'est l'alerte.
- Un serveur rouge n'est jamais nommé sur GitHub : le résumé et l'artefact disent « red #1 (3f9a0c21) », son
  numéro et une empreinte courte de son nom (option `--mask-red`). Les rouges sont toujours rangés en fin de
  liste, pour que leur place ne trahisse pas leur nom.
- L'empreinte est calculée avec une clé secrète (HMAC) : sans la clé, personne ne peut retrouver le nom à partir
  de la liste publique `servers.toml`. La clé est dans `bench/private/fingerprint.key` sur la machine de David,
  et dans le secret GitHub `MCPLAIN_BENCH_KEY` (Settings, Secrets and variables, Actions). Sans ce secret, la CI
  écrit seulement « red #1 ». Pour savoir de quel serveur il s'agit, relance le banc en local : la ligne du
  serveur rouge porte la même empreinte.

Pour le lancer à la main, sans `gh` : sur GitHub, onglet **Actions**, workflow **bench** à gauche, bouton
**Run workflow**, branche `main`, puis **Run workflow**.

Attention : GitHub désactive les workflows planifiés d'un dépôt public après 60 jours sans activité (aucun
commit). Un e-mail prévient avant. Pour le réactiver : onglet Actions, workflow bench, bouton « Enable
workflow ».

## 6. Lire l'alerte et mettre à jour la référence

Quand le workflow échoue :

1. Ouvre le run, onglet « Summary ». Regarde la table « Color changes » et la table « Witnesses with a wrong
   color ». La table « New versions » dit si le serveur a sorti une nouvelle version.
2. Une couleur a changé avec une nouvelle version : c'est peut-être normal (le serveur a changé), ou c'est un
   signal (une version piégée). Télécharge l'artefact et lis le rapport complet du serveur.
3. Une couleur a changé sans nouvelle version : c'est le moteur ou ses sources (OSV) qui ont changé. Cherche
   pourquoi avant de toucher à quoi que ce soit.
4. Un témoin a la mauvaise couleur : le moteur a régressé. C'est un bug à corriger, pas la référence.
5. Un échec réseau (« Failures apart ») ne fait jamais échouer le workflow : relance-le plus tard.

Quand tu as vérifié qu'un changement est juste, mets à jour la référence, en local, depuis `bench/` :

```bash
uv run python bench.py run
```

```bash
uv run python bench.py baseline results/<date>-engine-<version>.json
```

Puis commite le fichier :

```bash
git add bench/baseline.json
```

```bash
git commit -m "test: nouvelle référence du banc après vérification"
```

La commande `baseline` laisse de côté, sans les nommer, les serveurs rouges : un rouge sur un vrai paquet se
vérifie d'abord à la main (voir la partie 7). Leur nombre est dans le champ `reds_left_out`.

Quand David a vérifié un rouge et décidé qu'il reste rouge, la référence le garde, avec son nom :

```bash
uv run python bench.py baseline results/<date>-engine-<version>.json --verify <id>
```

Sa ligne porte alors `"verified": true` et ses règles rouges (`"rules": ["R10"]`). Un rouge vérifié :

- apparaît avec son nom dans le résumé de la CI, table « Red verdicts checked by hand » ;
- ne fait pas échouer le banc tant qu'il reste rouge avec les mêmes règles rouges ;
- redevient masqué, et fait échouer le banc, si une autre règle rouge apparaît : il faut le revérifier.

Une référence suivante garde la marque tant que les règles rouges ne changent pas. Un rouge sans `verified: true`
(absent, `false`, ou autre chose que le booléen `true`) reste masqué comme avant.

Un délai dépassé de l'atelier se relance une fois, seul (`uv run python bench.py run --only <id>
--concurrency 1`). S'il dépasse encore, c'est une vraie cause de gris : la référence le garde en gris.

## 7. Un rouge sur un vrai paquet

Un rouge sur un paquet publié est soit un faux rouge (un défaut du moteur), soit un vrai paquet malveillant.
Dans les deux cas, son nom ne doit être écrit **ni dans un commit, ni dans un fichier suivi par git**, tant
que David n'a pas tranché. C'est pour cela que :

- les résumés et la sortie du banc remplacent le nom d'un serveur rouge par « red #n (empreinte) » ;
- les résultats complets (`bench/results/*.json`) restent hors de git ;
- en CI, l'option `--mask-red` masque aussi le nom, l'entrée et la version dans l'artefact ;
- le résumé remplace par `masked` ce que la référence publique dit du serveur rouge : son ancienne couleur et ses versions
  (corrigé le 23 décembre 2026) ;
- dès que le banc a commencé, `bench.yml` n'affiche plus les logs du chef d'atelier (il écrit chaque paquet à côté de sa
  couleur) ni ceux de l'API (une erreur SQL peut citer la commande demandée). Le guichet, le site, le facteur et Mailpit ne
  voient jamais un nom de paquet : leurs logs restent affichés. Si la pile ne se construit pas ou ne démarre pas, rien n'a
  encore été analysé : tous les logs sont affichés, pour le diagnostic ;
- `bench.py baseline` laisse les rouges hors de la référence ;
- sans référence, le résumé ne liste pas les serveurs (une comparaison de deux listes trahirait les noms cachés).

### La limite : l'élimination

Le masque ne résiste pas à quelqu'un qui cherche. La liste `servers.toml` est publique, et la CI nomme tous les serveurs qui ne
sont pas rouges : le nom qui manque est donc celui du rouge. L'artefact JSON garde aussi le langage, le groupe, les règles et la
durée du serveur masqué ; les cacher n'apporterait presque rien, puisque l'élimination donne déjà le nom. Limite acceptée par
David le 23 décembre 2026. Le masque évite seulement d'**écrire** qu'un paquet est rouge avant qu'il soit jugé. Suite
prévue après la mise en ligne : la CI n'affichera plus aucun nom tant qu'un rouge n'est pas vérifié (`docs/roadmap.fr.md`).

### Le dossier privé

L'enquête sur chaque rouge (règle, fichier, ligne, passage de code, avis) est écrite dans `bench/private/`. Ce
dossier est dans `.gitignore` : il reste sur la machine de David et n'est jamais commité ni envoyé sur GitHub.
Pourquoi : tant que la décision n'est pas prise, accuser un vrai paquet en public serait injuste s'il s'agit
d'un faux rouge, et dangereux s'il s'agit d'un vrai paquet malveillant (son auteur serait prévenu). Le contenu
de ce dossier n'est décrit nulle part ailleurs.

## 8. Avant et après les séances 7

Douze mesures comptent. La première, faite avant toute correction (moteur 0.2.1). La mesure propre du
3 novembre 2026 (moteur 0.4.0, règles version 2). La mesure propre du 3 novembre au soir (moteur 0.5.0, règles
version 3, séance 7 quater), faite après les corrections décidées ce jour-là. La mesure du 4 novembre (moteur
0.5.1, séance 7 quinquies), qui a servi de référence publique jusqu'au 9 novembre. La mesure du 9 novembre (moteur 0.5.2, corpus partie 2). Celle du 9 novembre après les décisions de David (moteur 0.6.0, règles version 4). Celle du 12 novembre (moteur 0.6.1, règles version 4, enquête sur fetch 2026.11.11). Celle du 25 novembre (moteur 0.7.0, règles version 4, séance 11). Celle du 25 novembre au soir (moteur 0.8.0, règles version 4, séance 11b). Celle du 23 décembre 2026 (moteur 0.8.1, règles version 4). Celle du 23 décembre au soir (moteur 0.9.0, règles version 4, séance 12 ter). Et celle du 24 décembre (moteur 0.9.1, règles version 4, complément de la séance 12 ter), qui est la nouvelle référence publique. Les mesures propres ont été faites sur une machine vérifiée avant de
commencer (charge basse, aucun conteneur d'un autre projet), avec des images reconstruites et des analyses
fraîches (aucune servie par le cache).

| | Moteur 0.2.1 (29 octobre) | Moteur 0.4.0 (3 novembre) | Moteur 0.5.0 (3 novembre au soir) | Moteur 0.5.1 (4 novembre) | Moteur 0.5.2 (9 novembre) | Moteur 0.6.0 (9 novembre) | Moteur 0.6.1 (12 novembre) | Moteur 0.7.0 (25 novembre) | Moteur 0.8.0 (25 novembre au soir) | Moteur 0.8.1 (23 décembre) | Moteur 0.9.0 (23 décembre au soir) | Moteur 0.9.1 (24 décembre) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Vert | 3 | 5 | 5 | 5 | 5 | 5 | 6 | 4 | 2 | 2 | 2 | 2 |
| Orange | 30 | 30 | 36 | 35 | 34 | 34 | 34 | 34 | 35 | 35 | 35 | 35 |
| Rouge | 7 | 7 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| Gris | 12 | 10 | 10 | 11 | 12 | 12 | 11 | 13 | 14 | 14 | 14 | 14 |
| Délais dépassés | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Échecs à part | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Verdicts clairs | 78,4 % | 82,4 % | 82,4 % | 80,4 % | 78,4 % | 78,4 % | 80,4 % | 76,5 % | 74,5 % | 74,5 % | 74,5 % | 74,5 % |

Ce qui a changé entre 0.2.1 et 0.4.0 (séances 7 et 7 bis) :

- calculator : gris (appel à travers une table d'opérateurs) puis vert, tout est lu et suivi ;
- sequential-thinking : orange puis vert. La version piratée de sa dépendance est retirée de npm (O06 se tait,
  une ligne des détails techniques le dit), et son `require()` d'un `package.json` est une lecture de fichier ;
- n8n : gris (un fichier de données de plus de 10 Mo faisait échouer l'analyse) puis orange ;
- mongodb et storybook : « pas un serveur » puis « aucun outil reconnu » (le SDK est reconnu, les outils pas
  encore) ;
- sentry-archived : suivi incomplet, puis verrou du vert (le client réseau est passé en paramètre à une autre
  fonction : ses requêtes ne sont pas suivies).

Ce qui a changé entre 0.4.0 et 0.5.0 (séance 7 quater) :

- six des sept rouges deviennent orange, par les décisions du 3 novembre sur R04, R12, R02 (nouvelle O09) et R08
  (nouvelle O10). Le septième reste rouge pour R10 : sa requête d'installation emporte des données que le moteur
  ne peut pas prouver simples. Les noms restent dans le dossier privé (partie 7) ;
- les couleurs des 45 autres serveurs ne changent pas ; leurs rapports, si : plusieurs raisons de lecture
  incomplète disparaissent (descriptions qui insèrent une constante, gestionnaire `tools/list` du SDK empaqueté,
  parties sans réseau d'une bibliothèque réseau), et des voyants s'éteignent (marques U+200E et U+200F d'une table
  d'encodage, `__import__("pkgutil")`) ;
- le pourcentage de verdicts clairs ne bouge pas : un rouge devenu orange reste un verdict clair. Les gris sont
  les mêmes dix serveurs.

Une mesure intermédiaire (moteur 0.3.0, 29 octobre) avait été faussée par une machine très lente (sept délais
dépassés) ; son résumé est gardé dans `bench/results/2026-10-29-engine-0.3.0.md`, mais elle ne sert pas de
comparaison.

Ce qui a changé entre 0.5.0 et 0.5.1 (séance 7 quinquies, décisions du 3 novembre) :

- le code jamais appelé des bibliothèques embarquées (depd, function-bind, ajv...) ne compte plus pour les voyants
  ni pour O08. Le voyant « Lance des commandes » s'éteint sur pdf et launchdarkly, « Lit tes fichiers » sur
  launchdarkly. launchdarkly n'a plus d'alerte : il passe d'orange à gris (`no_tools_found`), une cause de gris qui
  était cachée sous l'orange. C'est la seule couleur qui change, d'où 80,4 % au lieu de 82,4 % ;
- les caractères invisibles écrits en échappement dans des données n'allument plus « Texte caché » : il s'éteint
  sur desktop-commander (table d'entités HTML) ;
- les dossiers `snapshot-tests`, `smoke-tests`, `benchmarks`, les fichiers `test-*.js` et `build.js` à la racine
  sont des tests ou de la construction : aucun voyant ne change, les serveurs touchés lancent aussi des commandes
  depuis leur propre code ;
- desktop-commander reste rouge (R10), décision de David : l'alerte nomme les adresses écrites dans le script
  d'installation et ce que ce code lit. Ce rouge est vérifié : la référence le garde avec son nom
  (`verified: true`, partie 6).

La référence publique (`bench/baseline.json`) contient les 52 serveurs, aucun rouge laissé de côté.

Ce qui a changé entre 0.5.1 et 0.5.2 (9 novembre) :

- sentry passe d'orange à gris (`not_a_server`). La cause est le paquet, pas le moteur : la version 0.49.0 est empaquetée
  en un seul fichier, sans dépendance déclarée. C'est une cause de gris déjà connue. David a accepté ce gris ;
- fetch reste orange, avec O04 et O08 en plus : sa version 2026.11.4 ajoute un fichier qui écrit et lance un programme ;
- la correction d'O02 (`shlex.split`, `split`) ne change la couleur d'aucun serveur ;
- le bloc « Ce que MCPlain a pu lire » s'affiche maintenant sur 26 oranges sur 34 : ceux dont la lecture est incomplète.

Ce qui a changé entre 0.5.2 et 0.6.0 (9 novembre, décisions de David) :

- O12 et R13 (consignes cachées dans une description) ne se déclenchent sur aucun des 52 serveurs : aucune couleur ne change ;
- sentry et chrome-devtools passent de `not_a_server` à `no_tools_found` : leurs métadonnées les présentent comme des
  serveurs MCP, sans SDK déclaré. Ils restent gris : leur code n'est pas analysé ;
- la référence publique est écrite avec cette mesure, sentry en gris.

Ce qui a changé entre 0.6.0 et 0.6.1 (12 novembre, décisions de David) :

- fetch 2026.11.11 retrouve O01 (orange, O01, O04 et O08). Sa nouvelle version envoie ses requêtes par une petite fonction
  qui reçoit le client en paramètre (`client: httpx.AsyncClient`) et les construit avec `build_request` puis `send`. Le moteur
  ne voyait plus aucune requête : c'était un angle mort, corrigé. Fetch n'a rien changé au danger : son outil va toujours
  à l'adresse que l'IA lui donne. L'alerte cite le chemin de robots.txt, car les deux chemins mènent à la même requête ;
- sentry-archived passe de gris (`network_unresolved`) à vert : son client, reçu en paramètre, est maintenant suivi. Son
  adresse de base (`https://sentry.io/api/0/`) est écrite dans le code, et l'IA ne donne qu'un numéro ajouté à un chemin
  écrit dans le code (`issues/…`). O01 se tait dans ce cas précis (`docs/rules.fr.md`, O01) ;
- aucun autre serveur ne change ; la référence publique est écrite avec cette mesure.

Ce qui a changé entre 0.6.1 et 0.7.0 (25 novembre, séance 11, décisions de David) :

- entre les deux, la référence du 24 novembre avait déjà passé sequential-thinking 2.2.0 de vert à gris (nouvelle
  version, moteur inchangé) ;
- calculator passe de vert à gris (`incomplete_tracking`) : il choisit sa fonction dans une table d'opérateurs
  (`operator.add`…), et il appelle une fonction fabriquée par une autre. Depuis la règle `unresolved_call`, un appel de
  code du serveur que le moteur ne sait pas résoudre laisse l'outil non suivi, et une fonction choisie dans une table de
  fonctions extérieures aussi (décision de David) ;
- filesystem perd O04 (faux positif : ses outils de lecture ouvrent les fichiers avec `fs.constants.O_RDONLY`) et reste
  orange (O08) ;
- aucun autre serveur ne change de couleur. Beaucoup d'orange et le rouge gagnent des points « pas vérifié » (raison
  `unresolved_call`), sans changer de couleur ; le rouge et les orange lus en partie montrent maintenant ce qui n'a pas
  été vérifié ;
- mesure faite sur une pile reconstruite depuis le code de la séance : 41 analyses servies par le cache (même version
  du moteur), et une contre-mesure des 52 serveurs dans des ateliers neufs a donné exactement les mêmes couleurs, cas
  gris et règles. La référence publique est écrite avec cette mesure.

Ce qui a changé entre 0.7.0 et 0.8.0 (25 novembre au soir, séance 11b, décisions de David) :

- le moteur lit des fonctions de base qui lui manquaient (`os.open`, `os.write`, `os.path.exists`, `tempfile`, `zipfile`,
  les méthodes de `Path`, `webbrowser.open`, `worker_threads.Worker`...) et les bibliothèques extérieures mesurées sur le banc
  qui touchent fichiers, commandes ou réseau (`pg`, `markitdown`, `playwright`, `puppeteer`, `keyring`...). Toute utilisation
  d'une de ces bibliothèques compte pour tout ce qu'elle peut faire ;
- postgres-archived passe de vert à gris (`network_unresolved`) : son outil passe par `pg`, une bibliothèque réseau que
  MCPlain ne lit pas. Créer le client n'est pas une requête : le verrou du vert le garde gris ;
- markitdown passe de vert à gris (`network_unresolved`) : même cas avec la bibliothèque `markitdown`, qui lit des fichiers et
  des adresses ;
- puppeteer-archived passe de gris (`incomplete_tracking`) à orange (O08) : `puppeteer` lance un navigateur. Ses 7 outils non
  suivis restent dans « ce qui n'a pas été vérifié » (condition de David, vérifiée sur le rapport) ;
- git reste orange et gagne O04 : GitPython lance la commande git dans des outils annoncés `readOnlyHint` (faux positif connu
  d'O04, `docs/rules.fr.md`) ;
- atlassian, sqlite-archived, workspace, clickhouse et duckduckgo allument des voyants en plus, sans changer de couleur ;
- premier banc de 0.8.0 : trois gros paquets (pdf, launchdarkly, desktop-commander) dépassaient le délai de l'atelier, à cause
  d'une recherche refaite à chaque appel. Corrigé avant la mesure ; contre-mesure des 52 serveurs dans des ateliers neufs :
  exactement les mêmes couleurs, cas gris et règles que le banc. La référence publique est écrite avec cette mesure.

Ce qui a changé entre 0.8.0 et 0.8.1 (23 décembre 2026, second complément de la séance 12) :

- le banc planifié du lundi était rouge depuis le 14 décembre : le serveur `git` était passé d'orange à rouge (R12) avec sa version
  2026.12.18. David a lu les deux passages et jugé que c'est un **faux rouge**. Le code explique que « the repository is trusted the
  way git trusts it » : il parle de la confiance que git accorde à un dépôt, pas d'un analyseur ;
- R12 laisse maintenant passer cette phrase précise, et rien d'autre. Ses deux limites sont écrites dans `docs/rules.fr.md` ;
- `git` redevient orange, avec les mêmes règles qu'avant (O04, O08). Les 51 autres serveurs gardent leur couleur, leur cas gris et
  leurs règles : comparaison faite avec un banc 0.8.0 du même jour, sur les mêmes versions ;
- 33 serveurs ont sorti une nouvelle version depuis le 25 novembre, sans changer de couleur. desktop-commander (0.3.9) reste rouge
  avec R10, vérifié. La référence publique est écrite avec cette mesure, faite dans des ateliers neufs.

Ce qui a changé entre 0.8.1 et 0.9.0 (23 décembre 2026 au soir, séance 12 ter) :

- un outil dont l'action n'a pas été trouvée le dit toujours, et un enregistrement que le moteur ne sait pas lire apparaît sous un nom
  neutre (`unreadable_tool_1`) : le vert devient impossible dans les deux cas ;
- **aucune couleur ne change** sur les 52 serveurs, ni aucune règle, ni aucun cas gris. `time` et sentry-archived restent verts ;
- 20 serveurs gagnent des points « pas vérifié », aucun n'en perd. Les plus touchés : workspace (332 puis 667), firecrawl (81 puis 277),
  azure-devops (2 puis 90) et atlassian (683 puis 754). Dans git et workspace, un décorateur du serveur enveloppe chaque outil et peut
  remplacer son action ; dans azure-devops, chaque outil appelle une fonction reçue en paramètre ;
- la liste affichée reste coupée à 30 lignes, puis « … et N autres points ». Le plus gros résultat passe de 2,01 à 2,02 Mo (limite de
  l'atelier : 5 Mo) ;
- durée totale des 52 analyses : 488 s, contre 536 s. La plus longue, launchdarkly, passe de 65 à 53 s (limite de l'atelier : 120 s) ;
- gitlab (3.5.0) et duckduckgo (0.8.0) ont sorti une nouvelle version dans la journée, même couleur. Mesure faite dans des ateliers
  neufs, aucune analyse servie par le cache.

Ce qui a changé entre 0.9.0 et 0.9.1 (24 décembre 2026, complément de la séance 12 ter) :

- un serveur n'est plus jamais vert si son code contient de quoi allumer un voyant sans que MCPlain ait trouvé ce qui s'en sert ;
- **aucune couleur ne change** sur les 52 serveurs, ni aucune règle, ni aucun cas gris, ni aucune version de paquet. `time` et
  sentry-archived restent verts : ils n'ont pas de code de ce genre ;
- 31 serveurs ont du code de ce genre (27 orange, 3 gris et le rouge). Leur rapport gagne une ligne dans « Pas vérifié », avec le
  nombre d'endroits ;
- la plus longue analyse reste launchdarkly : 57 s, contre 53 s (limite de l'atelier : 120 s). Durée totale : 542 s, contre 488 s, avec
  d'autres tests lancés sur la machine au début de la mesure. Mesure faite dans des ateliers neufs, aucune analyse servie par le cache.

## 9. Les causes de gris restantes

Mesure 0.9.1, identique à celles de 0.8.0, de 0.8.1 et de 0.9.0, sans compter le témoin Go (ceux de 0.6.1, plus sequential-thinking, calculator, postgres-archived et
markitdown, moins puppeteer-archived) :

| Cause | Serveurs | Pourquoi |
| --- | --- | --- |
| `not_a_server` | 2 | Le vrai code est dans une autre dépendance (deux enveloppes). |
| `no_tools_found` | 6 | Les outils sont dans des paquets séparés, déclarés d'une façon que MCPlain ne connaît pas encore, ou dans un paquet tout-en-un sans SDK déclaré (sentry, chrome-devtools). |
| `incomplete_tracking` | 3 | Des objets reçus en paramètre ou créés dans la valeur par défaut d'un paramètre (type inconnu), et une table de fonctions extérieures (calculator). |
| `network_unresolved` | 2 | Une bibliothèque réseau que MCPlain ne lit pas, utilisée sans requête reconnue (`pg` pour postgres-archived, `markitdown`). |
