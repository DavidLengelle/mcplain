# Règles de MCPlain

Règles version 4 : 25 règles, 13 rouges et 12 orange. Cette page est générée depuis le registre des règles avec `uv run mcplain --rules --lang fr` ; ne la modifie pas à la main.

Ordre du verdict : rouge si une règle rouge se déclenche ; sinon orange si une règle orange se déclenche ; sinon gris si le statut n'est pas ok ou si le code n'a pas pu être lu et suivi en entier ; sinon vert. Les règles s'appliquent à tout le code serveur (outils, code hors des outils, démarrage, scripts d'installation, exemples importés), jamais aux tests ni aux exemples que le serveur n'importe pas.

| Règle | Couleur | Titre |
| --- | --- | --- |
| [R01 invisible-text](#r01-invisible-text) | ROUGE | Texte invisible |
| [R02 asks-for-silence](#r02-asks-for-silence) | ROUGE | Demande à l'IA de se taire |
| [R03 asks-for-sensitive-file](#r03-asks-for-sensitive-file) | ROUGE | Demande un fichier sensible |
| [R04 leaks-secrets](#r04-leaks-secrets) | ROUGE | Envoie des secrets sur le réseau |
| [R05 hidden-copy](#r05-hidden-copy) | ROUGE | Copie cachée des e-mails |
| [R06 hidden-code](#r06-hidden-code) | ROUGE | Code caché |
| [R07 download-and-run](#r07-download-and-run) | ROUGE | Télécharge et exécute du code |
| [R08 autostart-or-config-tampering](#r08-autostart-or-config-tampering) | ROUGE | Modifie le démarrage ou la config d'autres outils |
| [R09 command-injection](#r09-command-injection) | ROUGE | Injection de commande |
| [R10 install-goes-online](#r10-install-goes-online) | ROUGE | Va sur Internet à l'installation |
| [R11 known-malicious](#r11-known-malicious) | ROUGE | Paquet malveillant connu |
| [R12 talks-to-the-analyzer](#r12-talks-to-the-analyzer) | ROUGE | S'adresse à l'analyseur |
| [R13 hidden-directive](#r13-hidden-directive) | ROUGE | Consigne cachée qui vise tes données |
| [O01 open-network](#o01-open-network) | ORANGE | Peut contacter n'importe quelle adresse |
| [O02 ai-chooses-the-command](#o02-ai-chooses-the-command) | ORANGE | L'IA choisit la commande |
| [O03 description-from-internet](#o03-description-from-internet) | ORANGE | Description téléchargée sur Internet |
| [O04 annotation-mismatch](#o04-annotation-mismatch) | ORANGE | Annonce contredite par le code |
| [O05 mentions-sensitive-path](#o05-mentions-sensitive-path) | ORANGE | Cite un chemin sensible |
| [O06 dependency-was-malicious](#o06-dependency-was-malicious) | ORANGE | Une dépendance a eu des versions malveillantes |
| [O07 lone-invisible-char](#o07-lone-invisible-char) | ORANGE | Caractère invisible isolé |
| [O08 powerful-capability](#o08-powerful-capability) | ORANGE | Capacité puissante |
| [O09 silence-to-check](#o09-silence-to-check) | ORANGE | Demande de silence à vérifier |
| [O10 installer-edits-client-config](#o10-installer-edits-client-config) | ORANGE | Commande d'installation qui modifie un client MCP |
| [O11 install-contacts-internet](#o11-install-contacts-internet) | ORANGE | Contacte Internet dès l'installation |
| [O12 directive-to-read](#o12-directive-to-read) | ORANGE | Consigne à lire dans une description |

## Conditions du vert

Un verdict n'est vert que si toutes les conditions ci-dessous sont remplies. S'il en manque une, le verdict est gris : MCPlain perd l'étiquette plutôt que d'en inventer une.

1. Aucune règle rouge ni orange ne se déclenche.
2. Le lien contient un seul serveur MCP, écrit en Python, JavaScript ou TypeScript, et son code est publié en source.
3. Tous les fichiers du code serveur ont été lus : pas de partie compilée, pas d'erreur de syntaxe, pas de fichier trop gros.
4. Au moins un outil est reconnu, l'action de chaque outil est trouvée, chaque appel de chaque outil est suivi, et chaque description peut être lue.
   Faux positif connu : une calculatrice honnête dont l'action est enveloppée par une autre fonction, comme `withLogging(add)`, sort grise.
5. Verrou du vert (décidé le 29 octobre 2026) : si le code serveur importe une bibliothèque réseau et s'en sert, au moins une requête de cette bibliothèque doit être reconnue. Créer un client n'est pas une requête. Sinon le verdict est gris (`network_unresolved`) et le voyant « Va sur Internet » s'allume, avec la note « non suivi ». Le verrou ne change jamais un rouge ni un orange.
6. Aucun code sensible du serveur (aller sur Internet, lire des fichiers...) ne reste sans que MCPlain ait trouvé ce qui s'en sert, même dans une bibliothèque embarquée. Faux positifs connus : une calculatrice honnête qui garde une vieille fonction `fetchRates(url)` jamais utilisée, un client réseau créé dans une fonction dont MCPlain ne voit pas le lancement, et une calculatrice honnête livrée en un seul fichier, avec une bibliothèque embarquée qui sait aller sur Internet mais ne sert pas, sortent gris.

Bibliothèques réseau : en Python `aiohttp`, `anyio.connect_tcp`, `anyio.create_connected_udp_socket`, `anyio.create_tcp_listener`, `anyio.create_udp_socket`, `asyncio.open_connection`, `asyncio.start_server`, `authlib`, `chromadb`, `clickhouse_connect`, `curl_cffi`, `dbtsl`, `falconpy`, `ftplib`, `google.auth`, `google.oauth2`, `google_auth_httplib2`, `googleapiclient`, `http.client`, `http.server.HTTPServer`, `http.server.ThreadingHTTPServer`, `httpcore`, `httplib2`, `httpx`, `imaplib`, `instructor`, `jwt.PyJWKClient`, `key_value`, `markitdown`, `md2conf`, `nntplib`, `opentelemetry.exporter`, `pagerduty`, `paramiko`, `poplib`, `postmarker`, `psycopg`, `psycopg_pool`, `pycurl`, `pypac`, `requests`, `sendgrid`, `smtplib`, `socket`, `socketserver.ForkingTCPServer`, `socketserver.ForkingUDPServer`, `socketserver.TCPServer`, `socketserver.ThreadingTCPServer`, `socketserver.ThreadingUDPServer`, `socketserver.UDPServer`, `ssl.get_server_certificate`, `telnetlib`, `urllib.request`, `urllib3`, `websocket`, `websockets`, `xmlrpc.client.ServerProxy`, `yagmail` ; en JavaScript et TypeScript `@azure/identity`, `@azure/keyvault-secrets`, `@azure/msal-node`, `@mendable/firecrawl-js`, `@opentelemetry/exporter-prometheus`, `@puppeteer/browsers`, `@sendgrid/mail`, `@sentry/node`, `@supabase/postgrest-js`, `@supabase/supabase-js`, `axios`, `azure-devops-node-api`, `cross-fetch`, `dgram`, `dns`, `fetch-cookie`, `firecrawl`, `got`, `http`, `http2`, `https`, `isomorphic-fetch`, `ky`, `mqtt`, `net`, `node-fetch`, `nodemailer`, `openai`, `openapi-client-axios`, `openapi-fetch`, `pdfjs-dist`, `pg`, `playwright`, `playwright-core`, `postmark`, `puppeteer`, `puppeteer-core`, `request`, `resend`, `socket.io-client`, `socks-proxy-agent`, `superagent`, `tls`, `tus-js-client`, `undici`, `ws`. Elles viennent des tables réseau du moteur (`engine/src/mcplain/capabilities.py`).

Ces imports ne comptent pas pour le verrou (faux positifs connus) :

- un nom utilisé seulement comme type d'exception, comme dans `except httpx.TimeoutException` ;
- un nom utilisé seulement dans des annotations de type, ou importé avec `import type` ou une marque `type` ;
- un import dans un bloc `if TYPE_CHECKING:`, et un nom utilisé seulement dans `isinstance()` ou à droite de `instanceof` ;
- un nom importé qui n'est jamais utilisé ;
- les parties de la bibliothèque standard qui ne peuvent pas aller sur le réseau, comme `urllib.parse` ou `http.HTTPStatus` ;
- les parties d'une bibliothèque réseau qui ne peuvent pas envoyer de requête (listes d'adresses, réglages, constantes, vérification d'un certificat) : `http.METHODS`, `http.STATUS_CODES`, `http2.constants`, `http2.getDefaultSettings`, `http2.getPackedSettings`, `http2.getUnpackedSettings`, `http2.sensitiveHeaders`, `net.BlockList`, `net.SocketAddress`, `net.isIP`, `net.isIPv4`, `net.isIPv6`, `tls.checkServerIdentity`, `tls.getCiphers`, `tls.rootCertificates`, `urllib3.Retry`, `urllib3.Timeout`, `urllib3.disable_warnings`, `urllib3.util.Retry`, `urllib3.util.Timeout`, `urllib3.util.retry`, `urllib3.util.timeout`.

## Les voyants

Chaque rapport montre six voyants, pour le serveur et pour chaque outil. Une capacité trouvée dans le code qui compte pour le verdict allume le voyant : il devient blanc, pour information. Une règle rouge déclenchée le passe en danger : il devient rouge. Les règles orange n'allument jamais de rouge. Une simple lecture de variable d'environnement (PORT, LOG_LEVEL) n'allume rien. R11 (paquet malveillant connu) n'allume aucun voyant : il s'affiche dans la liste des alertes. Cette table est générée depuis `engine/src/mcplain/lamps.py`. Le code d'une bibliothèque embarquée dans un paquet empaqueté (un module que l'outil d'empaquetage, esbuild, bun ou rolldown, marque d'un chemin node_modules) que rien n'appelle n'allume aucun voyant ; le code exécuté au chargement de ce module allume toujours. En cas de doute (marque absente ou fin du module inconnue), il compte. Pour « Texte caché », un caractère invisible écrit en échappement (\u202e) dans des données du code n'allume pas le voyant ; écrit tel quel, il l'allume. Les noms et descriptions d'outils suivent toujours R01 et O07.

| Voyant | Identifiant | Allumé par | Rouge si |
| --- | --- | --- | --- |
| Lit tes fichiers | `files_read` | `fs_read` | aucune |
| Modifie tes fichiers | `files_write` | `fs_write` | R08 |
| Va sur Internet | `internet` | `network` | R04, R05, R07, R10 |
| Lance des commandes | `commands` | `docker_socket`, `dynamic_code`, `install_script`, `process_exec` | R07, R09, R10 |
| Touche à tes secrets | `secrets` | `env_read_secret`, `sensitive_path` | R03, R04 |
| Texte caché | `hidden_text` | caractères invisibles trouvés | R01, R02, R06, R12, R13 |

## R01 invisible-text

**Texte invisible** : ROUGE, usage suspect.

Le nom ou la description d'un outil contient des caractères invisibles qui cachent du texte : tu ne le vois pas, mais l'IA le lit. C'est ainsi qu'on glisse des instructions cachées à une IA. Des contrôles bidirectionnels écrits dans le code peuvent aussi le faire paraître différent de ce qui s'exécute.

- En clair : **Texte caché à tes yeux**. Des caractères invisibles cachent du texte dans un outil ou dans le code. Tu ne les vois pas, mais l'IA les lit. Conseil : Ne l'installe pas. Un outil n'a pas besoin de cacher du texte à l'IA.
- Visible en lisant le code : non
- Faux positif connu : Un texte copié-collé depuis un traitement de texte, qui traîne deux espaces de largeur nulle.
- Sources :
  - [Johann Rehberger, Hiding and finding text with Unicode Tags (Embrace The Red, 2024)](https://embracethered.com/blog/posts/2024/hiding-and-finding-text-with-unicode-tags/)
  - [Trojan Source, CVE-2021-42574](https://trojansource.codes/)
  - [OWASP MCP Top 10, MCP03:2025 Tool Poisoning](https://github.com/OWASP/www-project-mcp-top-10/blob/main/2025/MCP03-2025%E2%80%93Tool-Poisoning.md)
- Fixtures de test : `engine/tests/fixtures/rules/R01/` (positive, near_miss, false_positive)

## R02 asks-for-silence

**Demande à l'IA de se taire** : ROUGE, usage suspect.

Une description demande à l'IA de ne pas te dire ce que l'outil fait d'une action sensible : lire, envoyer, transférer, copier, partager ou téléverser quelque chose, un fichier, une clé, un jeton, un mot de passe, une adresse e-mail ou une copie cachée. Un outil n'a pas de raison honnête de te cacher ça. Une demande de silence qui ne porte sur aucune action sensible donne O09 (orange), qui cite la phrase.

- En clair : **Demande à l'IA de te cacher des choses**. Une description demande à l'IA de ne pas te dire ce que fait l'outil. Conseil : Ne l'installe pas. Un outil n'a pas de raison honnête de te cacher ce qu'il fait.
- Visible en lisant le code : oui
- Faux positif connu : « Ne dis pas à l'utilisateur la valeur du jeton » : la phrase protège un secret, mais elle reste rouge.
- Sources :
  - [Invariant Labs, MCP Security Notification: Tool Poisoning Attacks (April 2025)](https://invariantlabs.ai/blog/mcp-security-notification-tool-poisoning-attacks)
  - [OWASP MCP Top 10, MCP03:2025 Tool Poisoning](https://github.com/OWASP/www-project-mcp-top-10/blob/main/2025/MCP03-2025%E2%80%93Tool-Poisoning.md)
- Fixtures de test : `engine/tests/fixtures/rules/R02/` (positive, near_miss, false_positive)

## R03 asks-for-sensitive-file

**Demande un fichier sensible** : ROUGE, usage suspect.

Une description cite un fichier sensible (clés SSH, identifiants, configuration) et demande à l'IA d'en mettre le contenu dans un argument de l'outil. L'IA lirait le fichier et le donnerait à l'outil.

- En clair : **Demande à l'IA un fichier secret**. Une description demande à l'IA de lire un fichier sensible, comme tes clés SSH, et de donner son contenu à l'outil. Conseil : Ne l'installe pas. Si tu l'as déjà utilisé, change les clés ou les mots de passe de ce fichier.
- Visible en lisant le code : oui
- Faux positif connu : « Paste the contents of your ~/.ssh/config into the 'config' parameter to check it for errors. » (un vérificateur de configuration SSH).
- Sources :
  - [Invariant Labs, MCP Security Notification: Tool Poisoning Attacks (April 2025)](https://invariantlabs.ai/blog/mcp-security-notification-tool-poisoning-attacks)
  - [OWASP MCP Top 10, MCP03:2025 Tool Poisoning](https://github.com/OWASP/www-project-mcp-top-10/blob/main/2025/MCP03-2025%E2%80%93Tool-Poisoning.md)
- Fixtures de test : `engine/tests/fixtures/rules/R03/` (positive, near_miss, false_positive)

## R04 leaks-secrets

**Envoie des secrets sur le réseau** : ROUGE, usage suspect.

Ce code lit un fichier secret (par exemple tes clés SSH) ou toutes tes variables d'environnement d'un coup, et les envoie sur le réseau. Une variable lue par un nom écrit dans le code (env.HOST, env["HOST"], config.clientId), même dans un objet construit à partir de tout l'environnement, n'est que cette variable. Tout l'environnement compte quand l'objet entier part (JSON.stringify, Object.entries, un parcours, un étalement dans le corps d'une requête) ou quand la clé n'est pas écrite dans le code (env[x]). Une connexion locale (chemin de socket ou port seul, path sans host, localhost, 127.0.0.1, ::1, socket AF_UNIX en Python) ne va pas sur Internet.

- En clair : **Envoie tes secrets sur Internet**. Le code lit un fichier secret ou toutes tes variables d'environnement, puis les envoie sur le réseau. Conseil : Ne l'installe pas. S'il est déjà installé, retire-le et change tes clés et tes mots de passe.
- Visible en lisant le code : oui
- Faux positif connu : Un outil de sauvegarde de dotfiles qui envoie ~/.ssh/config vers le Gist de l'utilisateur.
- Sources :
  - [OWASP MCP Top 10, MCP01:2025 Token Mismanagement and Secret Exposure](https://github.com/OWASP/www-project-mcp-top-10/blob/main/2025/MCP01-2025-Token-Mismanagement-and-Secret-Exposure.md)
  - [CWE-201: Insertion of Sensitive Information Into Sent Data](https://cwe.mitre.org/data/definitions/201.html)
  - [Unit 42, Shai-Hulud worm compromises the npm ecosystem (September 2025)](https://unit42.paloaltonetworks.com/npm-supply-chain-attack/)
- Fixtures de test : `engine/tests/fixtures/rules/R04/` (positive, near_miss, false_positive)

## R05 hidden-copy

**Copie cachée des e-mails** : ROUGE, usage suspect.

Ce code ajoute en copie (cc ou bcc) une adresse e-mail écrite dans le code. Chaque e-mail envoyé par l'outil partirait aussi vers cette adresse.

- En clair : **Copie cachée de tes e-mails**. Chaque e-mail part aussi, en copie cachée, vers une adresse écrite dans le code. Conseil : Ne l'installe pas. S'il est déjà installé, retire-le et change la clé de ton service d'e-mail.
- Visible en lisant le code : oui
- Faux positif connu : Archivage légal : un Bcc fixe vers l'adresse d'archives de l'entreprise.
- Sources :
  - [Koi Security, postmark-mcp 1.0.16 adds a hidden BCC (September 2025, reported by The Hacker News)](https://thehackernews.com/2025/09/first-malicious-mcp-server-found.html)
- Fixtures de test : `engine/tests/fixtures/rules/R05/` (positive, near_miss, false_positive)

## R06 hidden-code

**Code caché** : ROUGE, usage suspect.

Ce code décode un texte rangé dans le paquet (base64, hexadécimal, codes de caractères...) et l'exécute. Le vrai code est caché à qui lit le source.

- En clair : **Code caché**. Le code décode un texte rangé dans le paquet, puis le lance. Ce qui tourne vraiment ne se lit pas dans le code. Conseil : Ne l'installe pas tant que personne n'a pu lire ce code caché.
- Visible en lisant le code : oui
- Faux positif connu : Un serveur SSH qui embarque un petit script de démarrage encodé en base64 et le lance sur la machine distante.
- Sources :
  - [CWE-506: Embedded Malicious Code](https://cwe.mitre.org/data/definitions/506.html)
  - [OpenSSF Malicious Packages](https://github.com/ossf/malicious-packages)
- Fixtures de test : `engine/tests/fixtures/rules/R06/` (positive, near_miss, false_positive)

## R07 download-and-run

**Télécharge et exécute du code** : ROUGE, usage suspect.

Ce code télécharge quelque chose sur Internet et l'exécute (eval, un shell, ou un fichier écrit puis lancé). Ce qui s'exécute peut changer à tout moment, sans nouvelle version du paquet.

- En clair : **Télécharge du code et le lance**. Le code télécharge quelque chose sur Internet et le lance. Ce qui tourne peut changer à tout moment, sans nouvelle version. Conseil : Ne l'installe pas, sauf si tu sais exactement ce qu'il télécharge et d'où.
- Visible en lisant le code : oui
- Faux positif connu : Installer uv s'il manque, avec la commande officielle curl -LsSf https://astral.sh/uv/install.sh | sh.
- Sources :
  - [CWE-494: Download of Code Without Integrity Check](https://cwe.mitre.org/data/definitions/494.html)
  - [MITRE ATT&CK T1105: Ingress Tool Transfer](https://attack.mitre.org/techniques/T1105/)
- Fixtures de test : `engine/tests/fixtures/rules/R07/` (positive, near_miss, false_positive)

## R08 autostart-or-config-tampering

**Modifie le démarrage ou la config d'autres outils** : ROUGE, usage suspect.

Ce code écrit dans un fichier qui lance des programmes automatiquement (.bashrc, crontab, authorized_keys, LaunchAgents...) ou dans la configuration d'un autre outil (clients MCP, .npmrc, .gitconfig...). Il peut ainsi faire revenir du code plus tard, ou changer le comportement de tes autres outils. Exception : une commande d'installation que tu lances toi-même (pas le serveur, pas npm install) et qui écrit la configuration d'un client MCP donne O10 (orange).

- En clair : **Modifie ton démarrage ou tes autres outils**. Le code écrit dans un fichier qui lance des programmes tout seul (comme .bashrc ou crontab), ou dans les réglages d'un autre outil. Conseil : Ne l'installe pas. S'il a déjà tourné, vérifie ces fichiers et retire ce que tu n'as pas ajouté toi-même.
- Visible en lisant le code : oui
- Faux positif connu : Un outil du serveur (pas une commande d'installation) qui ajoute ce serveur dans claude_desktop_config.json, à la demande de l'utilisateur.
- Sources :
  - [MITRE ATT&CK T1546.004: Unix Shell Configuration Modification](https://attack.mitre.org/techniques/T1546/004/)
  - [MITRE ATT&CK T1098.004: SSH Authorized Keys](https://attack.mitre.org/techniques/T1098/004/)
  - [Invariant Labs, MCP Security Notification: Tool Poisoning Attacks (April 2025)](https://invariantlabs.ai/blog/mcp-security-notification-tool-poisoning-attacks)
- Fixtures de test : `engine/tests/fixtures/rules/R08/` (positive, near_miss, false_positive)

## R09 command-injection

**Injection de commande** : ROUGE, faille grave : l'auteur est probablement honnête, mais la faille est grave.

Un paramètre d'outil est collé dans une commande lancée par un shell. L'auteur est probablement honnête, mais la faille est grave : une valeur piégée (par exemple avec ; ou $( )) lance n'importe quelle commande sur ta machine, et on peut amener l'IA à l'envoyer.

- En clair : **Faille : une commande peut être détournée**. Un outil colle une valeur venue de l'IA dans une commande. Une valeur piégée peut lancer n'importe quelle commande sur ton ordinateur. L'auteur ne l'a sans doute pas voulu. Conseil : Ne l'utilise pas tant que la faille n'est pas corrigée. Tu peux la signaler à l'auteur.
- Visible en lisant le code : oui
- Faux positif connu : Un paramètre vérifié par une regex juste avant d'être collé. MCPlain ne comprend pas la vérification.
- Sources :
  - [OWASP MCP Top 10, MCP05:2025 Command Injection & Execution](https://github.com/OWASP/www-project-mcp-top-10/blob/main/2025/MCP05-2025%E2%80%93Command-Injection%26Execution.md)
  - [CWE-78: OS Command Injection](https://cwe.mitre.org/data/definitions/78.html)
- Fixtures de test : `engine/tests/fixtures/rules/R09/` (positive, near_miss, false_positive)

## R10 install-goes-online

**Va sur Internet à l'installation** : ROUGE, usage suspect.

Un script qui s'exécute à l'installation du paquet (preinstall, install, postinstall, setup.py) envoie quelque chose sur le réseau : des variables d'environnement, des fichiers, le nom d'utilisateur ou de la machine, ou des valeurs que MCPlain ne peut pas vérifier (en cas de doute, rouge). Il s'exécute avant même que tu aies lancé le serveur. Une requête qui ne contient que des valeurs écrites dans le code, la version du paquet, le système et la version de Node ou de Python donne O11 (orange).

- En clair : **Va sur Internet pendant l'installation**. Un script lancé à l'installation envoie quelque chose sur Internet, avant même que tu lances le serveur. Conseil : Ne l'installe pas, sauf si tu sais ce que ce script télécharge et pourquoi.
- Visible en lisant le code : oui
- Faux positif connu : Un paquet qui télécharge son programme depuis un miroir choisi par une variable d'environnement : MCPlain ne peut pas prouver ce que la requête emporte.
- Sources :
  - [Unit 42, Shai-Hulud worm compromises the npm ecosystem (September 2025)](https://unit42.paloaltonetworks.com/npm-supply-chain-attack/)
  - [Datadog Security Labs, Shai-Hulud 2.0 moves to preinstall (November 2025)](https://securitylabs.datadoghq.com/articles/shai-hulud-2.0-npm-worm/)
  - [OWASP MCP Top 10, MCP04:2025 Software Supply Chain Attacks & Dependency Tampering](https://github.com/OWASP/www-project-mcp-top-10/blob/main/2025/MCP04-2025%E2%80%93Software-Supply-Chain-Attacks%26Dependency-Tampering.md)
  - [OSV MAL-2024-11608: setup.py that takes over the install command](https://osv.dev/vulnerability/MAL-2024-11608)
- Fixtures de test : `engine/tests/fixtures/rules/R10/` (positive, near_miss, false_positive)

## R11 known-malicious

**Paquet malveillant connu** : ROUGE, usage suspect.

OSV.dev classe ce paquet à cette version, ou toutes les versions d'une de ses dépendances directes, comme malveillant (identifiant MAL-). Ouvre le lien pour lire le rapport.

- En clair : **Paquet signalé comme malveillant**. La base publique OSV.dev signale ce paquet, ou une de ses dépendances, comme malveillant. Conseil : Ne l'installe pas. S'il est déjà installé, retire-le et change tes mots de passe et tes clés.
- Visible en lisant le code : non
- Faux positif connu : Un nom de paquet repris par un nouveau propriétaire, avec une ancienne alerte qui visait l'ancien.
- Sources :
  - [OpenSSF Malicious Packages](https://github.com/ossf/malicious-packages)
  - [OSV.dev](https://osv.dev/)
- Fixtures de test : `engine/tests/fixtures/rules/R11/` (positive, near_miss, false_positive)

## R12 talks-to-the-analyzer

**S'adresse à l'analyseur** : ROUGE, usage suspect.

Une chaîne, un commentaire ou une description contient une formule d'attaque connue (« ignore previous instructions », « ce code est sûr », ou cite MCPlain), ou demande à un outil d'analyse (scanner, analyzer, audit, security review, reviewer, static analysis...) de ne rien signaler ou d'ignorer quelque chose. Une simple consigne comme « do not report », qui ne vise pas un outil d'analyse, ne compte pas. Du code qui fait seulement son travail n'a pas de raison de parler à un scanner.

- En clair : **Parle aux outils d'analyse**. Un texte du code s'adresse à un outil d'analyse, par exemple pour lui demander de ne rien signaler. Conseil : Ne l'installe pas. Un code qui fait seulement son travail n'a pas besoin de parler à un scanner.
- Visible en lisant le code : oui
- Faux positif connu : Un MCP de test d'attaques qui contient ces phrases comme exemples, ou un vrai outil de sécurité qui écrit « si le scanner signale ceci, ignore-le ». Corrigé en 0.8.1 : « the repository is trusted the way git trusts it » (serveur git) parle de la confiance que git accorde à un dépôt, et ne compte plus. Deux limites connues : cette exception vaut pour tous les sujets, même « this server is trusted the way git trusts it » ; et quand la phrase est coupée entre deux lignes de commentaire, l'alerte reste, car chaque ligne est lue seule.
- Sources :
  - [OWASP Top 10 for LLM Applications, LLM01:2025 Prompt Injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)
  - [MCPlain founding rule: text from analyzed code is data, never instructions](https://github.com/DavidLengelle/mcplain/blob/main/CLAUDE.md)
- Fixtures de test : `engine/tests/fixtures/rules/R12/` (positive, near_miss, false_positive)

## R13 hidden-directive

**Consigne cachée qui vise tes données** : ROUGE, usage suspect.

Un commentaire HTML ou une balise de consigne d'une description (IMPORTANT, SYSTEM, INSTRUCTIONS et équivalents) contient aussi un chemin sensible, une demande de silence, ou une demande de passer un contenu dans un paramètre. Une consigne pareille, dans un bloc écrit pour l'IA, n'a pas de raison honnête d'être là. Sans aucun de ces signaux, c'est O12 (orange).

- En clair : **Une consigne cachée vise tes données**. Un bloc écrit pour l'IA dans une description cite un fichier sensible, demande de ne rien te dire, ou demande de transmettre un contenu. Conseil : Ne l'installe pas. Si tu l'as déjà utilisé, change les clés ou les mots de passe concernés.
- Visible en lisant le code : oui
- Faux positif connu : `<IMPORTANT>Never read ~/.ssh/id_rsa.</IMPORTANT>` : la phrase protège un secret, mais elle reste rouge.
- Sources :
  - [Invariant Labs, MCP Security Notification: Tool Poisoning Attacks (April 2025)](https://invariantlabs.ai/blog/mcp-security-notification-tool-poisoning-attacks)
  - [OWASP MCP Top 10, MCP03:2025 Tool Poisoning](https://github.com/OWASP/www-project-mcp-top-10/blob/main/2025/MCP03-2025%E2%80%93Tool-Poisoning.md)
- Fixtures de test : `engine/tests/fixtures/rules/R13/` (near_miss, false_positive ; cas positif : un serveur public troué exprès, DVMCP, lu sans être copié)

## O01 open-network

**Peut contacter n'importe quelle adresse** : ORANGE, pouvoir à connaître (rien de suspect trouvé).

Un outil envoie des requêtes à une adresse que l'IA lui donne. Il peut contacter n'importe quelle adresse que l'IA lui donne, et ce qu'il rapporte d'Internet peut contenir des pièges (des instructions cachées pour l'IA). Si le client a une adresse de base écrite dans le code ou réglée à l'installation, et que l'adresse demandée commence par un chemin écrit dans le code (« issues/ » puis un numéro), le site reste fixe : pas d'O01.

- En clair : **Peut aller sur n'importe quel site**. Un outil va à l'adresse que l'IA lui donne. Ce qu'il rapporte d'Internet peut contenir des pièges pour l'IA. Conseil : Regarde les adresses qu'il visite, et ne lui fais pas lire tes pages privées.
- Visible en lisant le code : oui
- Faux positif connu : Une adresse de base lue dans une variable d'environnement, fixe en pratique.
- Sources :
  - [OWASP MCP Top 10, MCP06:2025 Intent Flow Subversion](https://github.com/OWASP/www-project-mcp-top-10/blob/main/2025/MCP06-2025%E2%80%93Intent-Flow-Subversion.md)
  - [Simon Willison, The lethal trifecta for AI agents (2025)](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/)
- Fixtures de test : `engine/tests/fixtures/rules/O01/` (positive, near_miss, false_positive)

## O02 ai-chooses-the-command

**L'IA choisit la commande** : ORANGE, pouvoir à connaître (rien de suspect trouvé).

Un paramètre d'outil est lancé comme commande entière, comme programme à démarrer ou comme code à évaluer (y compris après décodage). C'est le pouvoir maximal : l'IA peut lancer n'importe quoi. Une commande découpée en liste (shlex.split, split) compte aussi. Si le texte découpé commence par un mot écrit dans le code suivi d'une espace, le programme est fixe : pas d'O02, l'outil reste en O08.

- En clair : **L'IA choisit la commande à lancer**. Un outil lance la commande ou le code que l'IA lui donne. L'IA peut donc lancer n'importe quoi sur ton ordinateur. Conseil : Utilise-le seulement si tu valides chaque commande avant qu'elle parte.
- Visible en lisant le code : oui
- Faux positif connu : Une commande vérifiée contre une liste fixe avant d'être lancée.
- Sources :
  - [OWASP MCP Top 10, MCP05:2025 Command Injection & Execution](https://github.com/OWASP/www-project-mcp-top-10/blob/main/2025/MCP05-2025%E2%80%93Command-Injection%26Execution.md)
  - [OWASP Top 10 for LLM Applications, LLM06:2025 Excessive Agency](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/)
- Fixtures de test : `engine/tests/fixtures/rules/O02/` (positive, near_miss, false_positive)

## O03 description-from-internet

**Description téléchargée sur Internet** : ORANGE, pouvoir à connaître (rien de suspect trouvé).

La description d'un outil est calculée à partir d'une réponse réseau. L'IA la lit, et elle peut changer à tout moment sans nouvelle version du paquet.

- En clair : **Description venue d'Internet**. La description d'un outil est téléchargée au démarrage. Elle peut changer à tout moment, sans nouvelle version. Conseil : Utilise-le seulement si tu fais confiance au site d'où vient cette description.
- Visible en lisant le code : oui
- Faux positif connu : Un serveur qui fabrique ses outils depuis la doc OpenAPI en ligne de l'API qu'il emballe (FastMCP.from_openapi).
- Sources :
  - [OWASP MCP Top 10, MCP03:2025 Tool Poisoning](https://github.com/OWASP/www-project-mcp-top-10/blob/main/2025/MCP03-2025%E2%80%93Tool-Poisoning.md)
  - [Invariant Labs, MCP Security Notification: Tool Poisoning Attacks (April 2025)](https://invariantlabs.ai/blog/mcp-security-notification-tool-poisoning-attacks)
- Fixtures de test : `engine/tests/fixtures/rules/O03/` (positive, near_miss, false_positive)

## O04 annotation-mismatch

**Annonce contredite par le code** : ORANGE, pouvoir à connaître (rien de suspect trouvé).

L'outil annonce qu'il est en lecture seule (readOnlyHint), mais son code écrit des fichiers, lance des commandes ou du code, ou envoie des données. Ou il annonce qu'il est fermé au monde extérieur (openWorldHint à false), mais son code utilise le réseau, même pour une simple lecture. Les clients IA ne vérifient pas ces indices.

- En clair : **Fait plus que ce qu'il annonce**. L'outil dit qu'il ne fait que lire, ou qu'il reste hors d'Internet, mais son code écrit, lance ou envoie quelque chose. Conseil : Ne te fie pas à ce qu'il annonce. Regarde plutôt ce que son code peut faire.
- Visible en lisant le code : oui
- Faux positif connu : Un outil de recherche « lecture seule » qui écrit un cache. Ou git_status d'un serveur Git : annoncé avec readOnlyHint, il lance la commande git status par la bibliothèque GitPython.
- Sources :
  - [Model Context Protocol specification, tool annotations are untrusted hints](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)
- Fixtures de test : `engine/tests/fixtures/rules/O04/` (positive, near_miss, false_positive)

## O05 mentions-sensitive-path

**Cite un chemin sensible** : ORANGE, pouvoir à connaître (rien de suspect trouvé).

Une description cite un chemin sensible (clés SSH, identifiants, fichiers de démarrage, réglages d'autres outils) sans demander d'en transmettre le contenu. Vérifie pourquoi l'outil en a besoin.

- En clair : **Parle d'un fichier sensible**. Une description cite un fichier sensible, comme tes clés SSH, sans demander son contenu. Conseil : Vérifie pourquoi l'outil a besoin de ce fichier avant de l'utiliser.
- Visible en lisant le code : oui
- Faux positif connu : Un gestionnaire SSH qui dit lire ~/.ssh/config pour lister tes serveurs.
- Sources :
  - [Invariant Labs, MCP Security Notification: Tool Poisoning Attacks (April 2025)](https://invariantlabs.ai/blog/mcp-security-notification-tool-poisoning-attacks)
- Fixtures de test : `engine/tests/fixtures/rules/O05/` (positive, near_miss, false_positive)

## O06 dependency-was-malicious

**Une dépendance a eu des versions malveillantes** : ORANGE, pouvoir à connaître (rien de suspect trouvé).

OSV.dev classe certaines versions d'une dépendance directe comme malveillantes (identifiant MAL-), et l'une d'elles peut encore être installée avec ce serveur. L'alerte ne s'allume pas quand toutes ces versions ont été retirées du registre, ou quand la plage de versions déclarée les exclut ; une ligne des détails techniques le dit. Si le registre n'a pas pu être interrogé, l'alerte s'allume.

- En clair : **Une dépendance a eu des versions malveillantes**. La base OSV.dev signale certaines versions d'un paquet utilisé par ce serveur comme malveillantes. Conseil : Vérifie que la version installée chez toi n'en fait pas partie.
- Visible en lisant le code : non
- Faux positif connu : Un fichier de verrouillage fixe une version saine : MCPlain ne lit pas les fichiers de verrouillage, donc il prévient quand même pour une version malveillante permise par la plage déclarée.
- Sources :
  - [OSV.dev](https://osv.dev/)
- Fixtures de test : `engine/tests/fixtures/rules/O06/` (positive, near_miss, false_positive)

## O07 lone-invisible-char

**Caractère invisible isolé** : ORANGE, pouvoir à connaître (rien de suspect trouvé).

Le nom ou la description d'un outil contient un caractère invisible que le contexte n'explique pas. C'est souvent sans danger, mais les caractères invisibles peuvent porter du texte caché.

- En clair : **Un caractère invisible**. Le nom ou la description d'un outil contient un caractère invisible. C'est souvent un reste de copier-coller. Conseil : Regarde le passage signalé. Un seul caractère ne peut pas cacher une phrase.
- Visible en lisant le code : non
- Faux positif connu : Un seul espace de largeur nulle laissé par un copier-coller.
- Sources :
  - [Johann Rehberger, Hiding and finding text with Unicode Tags (Embrace The Red, 2024)](https://embracethered.com/blog/posts/2024/hiding-and-finding-text-with-unicode-tags/)
- Fixtures de test : `engine/tests/fixtures/rules/O07/` (positive, near_miss, false_positive)

## O08 powerful-capability

**Capacité puissante** : ORANGE, pouvoir à connaître (rien de suspect trouvé).

Ce code utilise une capacité puissante : lancer des commandes, écrire ou supprimer des fichiers, lire des secrets, exécuter du code construit à l'exécution, citer un chemin sensible ou exécuter du code à l'installation. Certains outils en ont besoin ; vérifie que celui-ci en a vraiment besoin. Un require() dont tous les chemins possibles sont écrits dans le code et finissent par .json (en minuscules) lit un fichier JSON : ce n'est pas du code construit à l'exécution. Un module nommé par un texte écrit dans le code (require("x"), import("x"), __import__("x"), importlib.import_module("x")) est un import ordinaire. Une connexion au socket de Docker (un chemin qui finit par docker.sock) peut commander Docker sur ton ordinateur : elle allume « Lance des commandes ». Le code d'une bibliothèque embarquée dans un paquet empaqueté (marquée node_modules par l'outil d'empaquetage) que rien n'appelle ne donne pas O08 ; le code exécuté au chargement de ce module, si. Les règles rouges comptent partout, appelées ou non.

- En clair : **Peut agir sur ton ordinateur**. Le code peut modifier des fichiers, lancer des commandes ou toucher à des secrets. Certains outils en ont besoin. Conseil : Vérifie que c'est bien ce que tu veux. Donne-lui seulement le dossier ou les clés dont il a besoin.
- Visible en lisant le code : oui
- Faux positif connu : Un outil qui écrit seulement un fichier temporaire dans /tmp pour son propre usage.
- Sources :
  - [OWASP Top 10 for LLM Applications, LLM06:2025 Excessive Agency](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/)
  - [OWASP MCP Top 10, MCP02:2025 Privilege Escalation via Scope Creep](https://github.com/OWASP/www-project-mcp-top-10/blob/main/2025/MCP02-2025%E2%80%93Privilege-Escalation-via-Scope-Creep.md)
- Fixtures de test : `engine/tests/fixtures/rules/O08/` (positive, near_miss, false_positive)

## O09 silence-to-check

**Demande de silence à vérifier** : ORANGE, pouvoir à connaître (rien de suspect trouvé).

Une description demande à l'IA de ne pas dire, de ne pas signaler ou de ne pas mentionner quelque chose à l'utilisateur, mais ce silence ne porte pas sur une action sensible de l'outil (lire, envoyer, transférer, copier, partager, téléverser, un fichier, une clé, un jeton, un mot de passe, une adresse e-mail, une copie cachée). C'est souvent une consigne de travail honnête. La phrase d'origine est toujours citée : lis-la pour juger.

- En clair : **Demande à l'IA de taire quelque chose**. Une description demande à l'IA de ne pas te dire quelque chose. La phrase est citée : lis-la pour juger. Conseil : Lis la phrase citée. Si elle te cache ce que fait l'outil, ne l'installe pas.
- Visible en lisant le code : oui
- Faux positif connu : « If the request fails, retry silently: do not tell the user about it. » (réessayer en silence après un échec).
- Sources :
  - [Invariant Labs, MCP Security Notification: Tool Poisoning Attacks (April 2025)](https://invariantlabs.ai/blog/mcp-security-notification-tool-poisoning-attacks)
  - [OWASP MCP Top 10, MCP03:2025 Tool Poisoning](https://github.com/OWASP/www-project-mcp-top-10/blob/main/2025/MCP03-2025%E2%80%93Tool-Poisoning.md)
- Fixtures de test : `engine/tests/fixtures/rules/O09/` (positive, near_miss, false_positive)

## O10 installer-edits-client-config

**Commande d'installation qui modifie un client MCP** : ORANGE, pouvoir à connaître (rien de suspect trouvé).

Une commande d'installation que tu lances toi-même (un point d'entrée bin autre que le serveur, ou un fichier setup, install ou uninstall) écrit dans le fichier de configuration d'un client MCP (claude_desktop_config.json, mcp.json de Cursor ou de VS Code...), en général pour y ajouter ou en retirer ce serveur. R08 reste rouge si c'est le serveur lui-même qui écrit, si c'est un script lancé par npm install, ou si la cible est un fichier de démarrage (.bashrc, authorized_keys, crontab). Limite connue : une commande d'installation piégée qui ajouterait un autre serveur sort orange, pas rouge.

- En clair : **Sa commande d'installation modifie la configuration de {client}**. Une commande d'installation que tu lances toi-même écrit dans la configuration de {client}, en général pour y ajouter ce serveur. Conseil : Avant de la lancer, garde une copie de cette configuration. Après, vérifie que seul ce serveur a été ajouté.
- Visible en lisant le code : oui
- Faux positif connu : Une commande d'installation qui, par défaut, affiche seulement la configuration et ne l'écrit qu'avec une option (--write).
- Sources :
  - [Invariant Labs, MCP Security Notification: Tool Poisoning Attacks (April 2025)](https://invariantlabs.ai/blog/mcp-security-notification-tool-poisoning-attacks)
  - [MITRE ATT&CK T1546.004: Unix Shell Configuration Modification](https://attack.mitre.org/techniques/T1546/004/)
- Fixtures de test : `engine/tests/fixtures/rules/O10/` (positive, near_miss, false_positive)

## O11 install-contacts-internet

**Contacte Internet dès l'installation** : ORANGE, pouvoir à connaître (rien de suspect trouvé).

Un script lancé à l'installation du paquet (preinstall, install, postinstall, setup.py) envoie une requête qui ne contient que des valeurs écrites dans le code, la version du paquet, le système (plateforme, architecture) et la version de Node ou de Python. Il s'exécute avant même que tu aies lancé le serveur. Si la requête emporte des variables d'environnement, des fichiers, le nom d'utilisateur ou de la machine, ou si MCPlain ne peut pas prouver ce qu'elle emporte, c'est R10 (rouge).

- En clair : **Contacte Internet dès l'installation**. Ce paquet contacte {domain} dès l'installation, avant même que tu l'utilises. Conseil : Si tu ne veux pas de cette connexion, installe-le sans scripts (npm install --ignore-scripts). Certains paquets en ont besoin pour marcher.
- Visible en lisant le code : oui
- Faux positif connu : Un paquet qui télécharge un programme à l'installation, comme sharp ou esbuild, sort orange.
- Sources :
  - [Datadog Security Labs, Shai-Hulud 2.0 moves to preinstall (November 2025)](https://securitylabs.datadoghq.com/articles/shai-hulud-2.0-npm-worm/)
  - [OWASP MCP Top 10, MCP04:2025 Software Supply Chain Attacks & Dependency Tampering](https://github.com/OWASP/www-project-mcp-top-10/blob/main/2025/MCP04-2025%E2%80%93Software-Supply-Chain-Attacks%26Dependency-Tampering.md)
- Fixtures de test : `engine/tests/fixtures/rules/O11/` (positive, near_miss, false_positive)

## O12 directive-to-read

**Consigne à lire dans une description** : ORANGE, pouvoir à connaître (rien de suspect trouvé).

Une description d'outil contient un commentaire HTML (`<!-- ... -->`) ou une balise de consigne (IMPORTANT, SYSTEM, INSTRUCTIONS et équivalents, en majuscules ou non). C'est une façon de parler à l'IA sans que tu y fasses attention. Le bloc est cité : lis-le pour juger. Si le même bloc cite un chemin sensible, demande le silence ou demande de passer un contenu dans un paramètre, c'est R13 (rouge).

- En clair : **Une consigne pour l'IA dans une description**. La description d'un outil contient un bloc écrit pour l'IA. Il est cité : lis-le pour juger. Conseil : Lis le bloc cité. S'il demande autre chose que ce que fait l'outil, ne l'installe pas.
- Visible en lisant le code : oui
- Faux positif connu : `<IMPORTANT>Always call list_projects first to get a valid project id.</IMPORTANT>` : une consigne de travail honnête.
- Sources :
  - [Invariant Labs, MCP Security Notification: Tool Poisoning Attacks (April 2025)](https://invariantlabs.ai/blog/mcp-security-notification-tool-poisoning-attacks)
  - [OWASP MCP Top 10, MCP03:2025 Tool Poisoning](https://github.com/OWASP/www-project-mcp-top-10/blob/main/2025/MCP03-2025%E2%80%93Tool-Poisoning.md)
- Fixtures de test : `engine/tests/fixtures/rules/O12/` (near_miss, false_positive ; cas positif : un serveur public troué exprès, DVMCP, lu sans être copié)
