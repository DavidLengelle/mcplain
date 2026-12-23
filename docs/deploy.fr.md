# La mise en ligne de MCPlain

Ce guide explique comment installer MCPlain sur un serveur Linux neuf, exposé sur Internet. C'est toi qui tapes toutes les
commandes sur le serveur. Claude écrit les fichiers, mais il ne se connecte jamais à un serveur (CLAUDE.md, règle 15).
Séance 12, faite le 4 décembre 2026, terrain de répétition changé le 23 décembre 2026.

Le même jeu de fichiers sert deux fois :

1. une **répétition** (`essai.mcplain.dev`) sur le VPS OVH de la production, tout juste acheté ;
2. la **production** (`mcplain.dev`) sur **ce même VPS**, après avoir réinstallé son système depuis l'espace client : tout est
   refait de zéro.

Pour chaque étape, ce guide donne : ce que tu fais, la commande exacte, ce que tu dois voir, et ce qui ne s'annule pas
facilement (marqué ⚠).

## 1. Le tableau d'ensemble

```
visiteur ──HTTPS 443──> Caddy ──> site (web) ──/api/auth/*──> guichet
                                             └─/api/*──────> API
                                             └─/umami/...──> Umami (deux chemins seulement)
chef d'atelier ──> relais egress-fetch ──> GitHub, npm, PyPI, OSV (6 noms)
rédacteur      ──> relais egress-ai    ──> api.anthropic.com
facteur        ──> relais egress-mail  ──> smtp.tem.scaleway.com:587 (production seulement)
atelier : aucun réseau
```

- **Caddy** est le seul conteneur qui publie des ports (80 et 443). Il ne parle qu'au site. Il obtient tout seul ses
  certificats Let's Encrypt.
- **Aucun autre port public** : ni l'API, ni le guichet, ni PostgreSQL. Le tableau d'Umami et Mailpit écoutent sur
  `127.0.0.1` du serveur : tu les atteins seulement par un tunnel SSH (section 8).
- **Le filtre de sortie** : en production, les réseaux `front`, `back` et `umami_web` sont « internes ». Un service branché
  dessus n'a aucune route vers Internet. Seuls trois petits relais nginx sortent, chacun pour un seul service et une liste
  fixe de noms. C'est comme un standard téléphonique qui ne compose que les numéros de sa liste.

### Les fichiers

| Fichier | Rôle |
| --- | --- |
| `deploy/compose.prod.yaml` | la surcouche de `compose.yaml` pour la production (Caddy, relais, réseaux internes, réglages forcés) |
| `deploy/Caddyfile` | le relais HTTPS |
| `deploy/egress/fetch.conf`, `ai.conf`, `mail.conf` | les trois relais de sortie (nginx, module stream) |
| `deploy/env/rehearsal.env.example`, `production.env.example` | les modèles de `.env`, sans aucun secret |
| `deploy/server/deploy.sh` | le déploiement : contrôles, CI verte, sauvegarde, checkout, build, démarrage, santé |
| `deploy/server/ci_check.py` | la décision sur la CI d'un commit, appelée par `deploy.sh` (section 9) |
| `deploy/server/backup.sh` | la sauvegarde chiffrée des deux bases |
| `deploy/server/restore.sh` | la restauration sur le serveur |
| `deploy/server/check-server.sh` | le contrôle en lecture seule du serveur et de la pile |
| `deploy/server/systemd/` | le service et le minuteur de la sauvegarde de nuit |
| `deploy/server/sshd-mcplain.conf`, `daemon.json`, `unattended-reboot.conf` | les réglages de SSH, de Docker et du redémarrage automatique |
| `deploy/pc/ssh-config.example` | les lignes à ajouter à `~/.ssh/config` sur ton PC |
| `deploy/pc/fetch-backups.sh` | la récupération des sauvegardes sur ton PC |
| `deploy/pc/restore-test.sh` | le test de restauration sur ton PC |

### Un seul réglage de domaine

`.env` contient `COMPOSE_FILE=compose.yaml:deploy/compose.prod.yaml`. Ainsi, **chaque** commande `docker compose` du serveur
lit la surcouche, y compris `scripts/make-admin.sh`, `scripts/reset-admin-2fa.sh` et `scripts/umami-first-setup.sh`.

`MCPLAIN_DOMAIN` est le seul réglage de domaine. La surcouche en tire :

- `MCPLAIN_PUBLIC_URL=https://<domaine>` pour l'API, le guichet et le facteur. Cela donne l'URL de base de Better Auth, ses
  origines de confiance, le contrôle `Origin` de `/admin` et les liens des e-mails ;
- `MCPLAIN_CORS_ORIGINS` ;
- l'expéditeur des e-mails, `MCPlain <no-reply@<domaine>>` ;
- le site déclaré dans Caddy ;
- le site suivi par Umami (`scripts/umami-first-setup.sh` lit le domaine dans `.env`).

La CSP du site ne contient aucun domaine (seulement `'self'`) : rien à régler.

### Les réglages forcés par la surcouche

Ces valeurs sont écrites dans `deploy/compose.prod.yaml`. Une ligne de `.env` ne peut pas les changer.

| Réglage | Valeur | Pourquoi |
| --- | --- | --- |
| `MCPLAIN_TRUSTED_PROXY_HOPS` | `2` | section 2 |
| `MCPLAIN_ALLOW_BENCH_ROLE` | `false` | jamais de compte de banc sur un serveur |
| `MCPLAIN_APP_CREATEDB` (migrate) | `false` | `mcplain_app` perd le droit de créer des bases ; seule la pile de dev le garde, pour ses tests |
| ports de l'API et du site | aucun | le site n'est joignable que par Caddy |

Les tests statiques (`api/tests/test_deploy.py`) vérifient tout cela sur la configuration fusionnée des deux cibles.

## 2. Pourquoi MCPLAIN_TRUSTED_PROXY_HOPS vaut 2

Ce réglage dit combien de relais à nous écrivent dans `X-Forwarded-For`, en comptant depuis la droite.

1. Le visiteur se connecte à Caddy. Caddy ne fait confiance à aucun relais avant lui : il **jette** tout `X-Forwarded-For`
   envoyé par le visiteur et écrit la vraie adresse.
2. Caddy relaie vers le site. `web/client-ip.js` **ajoute** l'adresse de la connexion, c'est-à-dire celle de Caddy :
   `<visiteur>, <caddy>`.
3. Le site relaie `/api/*` vers l'API et `/api/auth/*` vers le guichet sans rien ajouter (Next.js garde l'en-tête).
4. Le 2ᵉ élément depuis la droite est le visiteur, pour les trois lecteurs : `visitor_ip` (API), `limiterAddress` (guichet)
   et `visitorAddress` (relais Umami).

**Prouvé le 4 décembre 2026 sur le poste de dev**, avec le vrai Caddy, le vrai site et un service d'écho à la place de l'API,
du guichet et d'Umami. Une requête portait le faux en-tête `X-Forwarded-For: 203.0.113.7`. L'API et le guichet ont reçu
`192.168.112.1, 192.168.80.3` (la vraie adresse, puis celle de Caddy). Les vrais lecteurs, avec 2 relais, ont tous donné
`192.168.112.1`. Le relais Umami a envoyé `x-mcplain-visitor-ip: 192.168.112.1`. Personne n'a vu `203.0.113.7`. Avec 1 relais, tous
les visiteurs auraient eu l'adresse de Caddy, donc un seul quota pour tout le monde.

**À vérifier une fois en ligne** : deux visiteurs sur deux réseaux différents (ton PC et ton téléphone en 4G, sans compte)
doivent voir deux compteurs différents.

## 3. Le filtre de sortie

| Service | Peut joindre | Comment |
| --- | --- | --- |
| chef d'atelier | api.github.com, codeload.github.com, registry.npmjs.org, pypi.org, files.pythonhosted.org, api.osv.dev (port 443) | relais `egress-fetch` |
| rédacteur | api.anthropic.com (port 443) | relais `egress-ai` |
| facteur | smtp.tem.scaleway.com:587 en production ; Mailpit en répétition | relais `egress-mail` (profil `smtp`) |
| Caddy | Internet (Let's Encrypt) | réseau `edge` |
| Umami, Mailpit | un réseau normal à part, seulement pour leur port 127.0.0.1 | télémétrie coupée |
| API, guichet, site, PostgreSQL, migrate | rien | réseaux internes seulement |
| atelier | rien | `network_mode: none` |

Comment un relais marche :

- Sur le réseau interne de son unique client, le relais porte les **vrais noms en alias DNS**. Le chef d'atelier demande
  `pypi.org` : Docker lui répond l'adresse du relais. Un autre nom ne se résout pas du tout.
- Le relais lit le nom demandé dans le début de la connexion TLS (le SNI). S'il est dans sa liste, il se connecte à ce nom ;
  sinon il ferme. Le TLS reste de bout en bout : le relais ne voit ni la clé Anthropic ni le contenu.
- Le relais du facteur n'a pas de nom à lire : le port 587 commence en clair (STARTTLS). Il a donc **une destination fixe**,
  `smtp.tem.scaleway.com:587`. Le facteur vérifie lui-même STARTTLS, le certificat et le nom d'hôte (section 13).
- Le relais résout les vrais noms avec **Quad9** (`9.9.9.9`, `149.112.112.112`), ton choix. Le DNS de Docker lui
  redonnerait sa propre adresse, à cause des alias.

Les listes sont vérifiées par un test : la liste du relais `egress-fetch` est égale à `ALLOWED_HOSTS` du moteur, et celle
du relais `egress-ai` à l'adresse de `ai_client.py`.

**Prouvé le 4 décembre 2026 sur le poste de dev** (pile de production complète) :

- le chef d'atelier ouvre une connexion TLS vérifiée vers ses 6 noms, et rien d'autre ; même en envoyant un autre nom tout
  droit au relais, la connexion est coupée ;
- le rédacteur joint seulement api.anthropic.com (poignée de main TLS seulement, aucune requête à l'IA) ;
- l'API et le facteur (en répétition) ne résolvent aucun nom extérieur ;
- une vraie analyse (`uvx mcp-server-time`) est passée par le relais.

Sur ce poste, le réseau local refuse les requêtes DNS vers Quad9. L'essai a donc utilisé le résolveur de Docker Desktop,
dans une copie des fichiers de configuration. **Sur le serveur, vérifie dès la première répétition** que le relais résout
bien (section 6, étape 15).

## 4. Le socket Docker (étude, rien d'installé)

Le chef d'atelier tient le socket Docker : qui le contrôle contrôle le serveur. Trois pistes ont été étudiées :

- **Docker rootless** : écarté. Les ports publiés passent par rootlesskit, et Caddy verrait alors une seule adresse pour
  tous les visiteurs. Les quotas par adresse seraient cassés. En plus, les profils AppArmor ne s'appliquent pas, et les
  limites de mémoire demandent une délégation cgroup.
- **Proxy de socket** : écarté. Il filtre l'adresse et la méthode d'un appel, pas son contenu. Or le chef doit pouvoir créer
  un conteneur (`POST /containers/create`), et le danger est justement dans le corps de cet appel.
- **gVisor (`runsc`) pour l'atelier seulement** : la meilleure piste, plus tard. L'atelier, qui lit du code hostile, aurait
  un noyau à lui en espace utilisateur. `network none` reste valable. Il faut un nouveau dépôt apt (Google) et une mesure de
  vitesse. À proposer après une semaine en ligne.

**Pour le premier jour** : Docker classique, socket dans le chef seul. Le filtre de sortie limite ce qu'un chef compromis
pourrait envoyer, et AppArmor `docker-default` et seccomp sont vérifiés par `deploy.sh` et `check-server.sh`.

## 5. Sur ton PC, une seule fois

### Étape 1. La clé SSH réservée aux serveurs

```
ssh-keygen -t ed25519 -a 100 -f ~/.ssh/mcplain_ed25519 -C mcplain
```

Choisis une **phrase de passe** forte, et range-la dans ton gestionnaire de mots de passe.

**Tu dois voir** deux fichiers : `~/.ssh/mcplain_ed25519` (privé) et `~/.ssh/mcplain_ed25519.pub` (public).

Cette clé n'est jamais chargée dans un agent SSH (`IdentityAgent none`, étape 3). Un programme qui tourne sur ton PC, Claude
compris, ne peut pas s'en servir sans sa phrase de passe. C'est le vrai verrou.

### Étape 2. La clé de chiffrement des sauvegardes (age)

```
sudo apt install -y age
mkdir -p ~/.config/mcplain && chmod 700 ~/.config/mcplain
age-keygen -o ~/.config/mcplain/backup-identity.txt
```

**Tu dois voir** `Public key: age1...`. Cette clé publique ira sur le serveur. Copie **tout le fichier**
`backup-identity.txt` (la ligne `AGE-SECRET-KEY-...`) dans ton gestionnaire de mots de passe.

⚠ Sans cette clé privée, **toutes** les sauvegardes sont illisibles. Elle ne va jamais sur un serveur.

### Étape 3. ~/.ssh/config

Ajoute à la fin de `~/.ssh/config` le contenu de `deploy/pc/ssh-config.example` (sans effacer ce qui y est déjà), puis :

```
touch ~/.ssh/known_hosts_mcplain && chmod 600 ~/.ssh/config ~/.ssh/known_hosts_mcplain
```

Tu remplaceras l'adresse `203.0.113.10`, aux deux endroits, par la vraie adresse IPv4 donnée par OVH. La répétition et la
production utilisent le même serveur, donc la même adresse.

`HostKeyAlias` range la clé d'hôte sous le **nom** (`mcplain-essai` ou `mcplain-prod`) et pas sous l'adresse. Sans lui, SSH
refuserait la connexion après la réinstallation : même adresse, mais une clé d'hôte neuve.

### Étape 4. Interdire ssh, scp, rsync et sftp à Claude Code

Si `~/.claude/settings.json` existe déjà, ce petit programme **ajoute** la règle sans rien effacer. Il garde d'abord une
copie (`settings.json.bak`) :

```
cp -n ~/.claude/settings.json ~/.claude/settings.json.bak 2>/dev/null || true
python3 - <<'EOF'
import json
from pathlib import Path

path = Path.home() / ".claude" / "settings.json"
data = {}
if path.exists():
    data = json.loads(path.read_text(encoding="utf-8"))
deny = data.setdefault("permissions", {}).setdefault("deny", [])
for rule in ("Bash(ssh:*)", "Bash(scp:*)", "Bash(rsync:*)", "Bash(sftp:*)"):
    if rule not in deny:
        deny.append(rule)
path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
print("deny:", deny)
EOF
```

**Tu dois voir** `deny: [...]` avec les quatre règles, en plus de celles que tu avais. Si le fichier n'existait pas, il est
créé avec ces seules règles.

## 6. La répétition (essai.mcplain.dev)

### Étape 1. Commander le VPS et régler le DNS

Dans l'espace client OVH : un **VPS-2** (4 vCPU, 8 Go, 75 Go), image **Ubuntu 26.04** (sinon 24.04), avec la clé publique
`~/.ssh/mcplain_ed25519.pub`. Note son adresse **IPv4**.

⚠ **Le lieu : un datacentre classique en France** (par exemple Gravelines ou Strasbourg), **jamais une « Local
Zone »** (elle peut apparaître avec les lettres « LZ »). Pourquoi :

- les ports SMTP y sont bloqués, sans moyen de les ouvrir : le facteur ne pourrait envoyer **aucun e-mail** ;
- il n'y a **pas d'Anti-DDoS** ;
- d'autres fonctions y manquent (adresses IP supplémentaires, répartiteur de charge).

Source : [FAQ des VPS d'OVH](https://docs.ovhcloud.com/en/guides/bare-metal-cloud/virtual-private-servers/vps-faq).

Puis le DNS de `mcplain.dev` chez OVH : un enregistrement **A** `essai` vers cette IPv4. **Aucun enregistrement AAAA**. Sans
IPv6 dans Docker, un visiteur IPv6 arriverait avec l'adresse de la passerelle, et tous les visiteurs IPv6 partageraient
un seul quota.

**Tu dois voir**, sur ton PC, après quelques minutes : `getent hosts essai.mcplain.dev` donne l'IPv4.

Dans `~/.ssh/config`, mets cette IPv4 sur les deux lignes `HostName`.

**À savoir** : `essai.mcplain.dev` sera **visible publiquement**. Chaque certificat est inscrit dans des registres publics
(Certificate Transparency), que des robots lisent en continu. Des inconnus trouveront donc le site pendant la répétition :
n'y mets aucune vraie donnée.

### Étape 2. Première connexion et ton utilisateur d'administration

```
ssh -o User=ubuntu mcplain-essai
```

Le nom de l'utilisateur est dans l'e-mail de livraison d'OVH (`ubuntu` pour une image Ubuntu). SSH montre l'empreinte de la clé
du serveur : si OVH donne le journal de démarrage du VPS, compare-la avec les lignes `SSH HOST KEY FINGERPRINTS`. Puis, sur le
serveur, attends la fin de la préparation automatique :

```
cloud-init status --wait
```

**Tu dois voir** `status: done`. Crée ensuite ton utilisateur, **avant** la grosse mise à jour :

```
sudo adduser david
sudo usermod -aG sudo david
sudo install -d -m 700 -o david -g david /home/david/.ssh
sudo install -m 600 -o david -g david /home/ubuntu/.ssh/authorized_keys /home/david/.ssh/authorized_keys
```

`adduser` demande un mot de passe : il sert à `sudo`, et à la **console KVM** si SSH tombe en panne. Elle ne connaît pas ta clé
SSH. Range-le dans ton gestionnaire. Choisis-le sans caractère difficile : la console peut avoir un clavier américain.

**Garde cette session ouverte.** Dans un **second** terminal du PC :

```
ssh mcplain-essai
sudo -v
```

**Tu dois voir** une connexion sans mot de passe SSH (seulement la phrase de passe de la clé), puis `sudo` qui accepte ton mot
de passe.

### Étape 3. La première mise à jour, sans perdre SSH

Un client d'OVH a perdu SSH sur un VPS neuf en Ubuntu 26.04 pendant `apt upgrade`, au paquet `console-setup`
([forum OVH, septembre 2026](https://community.ovhcloud.com/t/vps-2-lz-2027-lenteurs-inacceptables-et-ubuntu-instable/54007)).
C'est un seul témoignage, sans solution publiée. Ces précautions ne coûtent rien.

1. Ouvre la console KVM du VPS dans l'espace client (onglet **KVM Console**) et connecte-toi en `david`, pour vérifier que ton
   secours marche. Puis ferme-la.
2. En SSH, en tant que `david`, travaille dans `tmux` : si la connexion coupe, la mise à jour continue.

   ```
   sudo apt-get update && sudo apt-get install -y tmux
   tmux new -s maj
   ```

3. Lance la mise à jour. Elle ne pose aucune question et garde les fichiers de configuration déjà en place :

   ```
   sudo env DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a apt-get -y \
       -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold full-upgrade
   ```

   Si la connexion coupe, reconnecte-toi et tape `tmux attach -t maj`.
4. **Avant de redémarrer**, vérifie que rien n'est à moitié installé et que SSH est sain :

   ```
   sudo dpkg --audit
   sudo sshd -t && echo "sshd OK"
   ```

   **Tu dois voir** `sshd OK`, et rien pour `dpkg --audit`.
5. **Toujours avant de redémarrer**, sans fermer ta session, ouvre une **nouvelle** connexion depuis un autre terminal du PC :

   ```
   ssh mcplain-essai true && echo "seconde connexion OK"
   ```

   Si elle échoue, **ne redémarre pas** : ta session ouverte est ta meilleure chance. Regarde `systemctl status ssh.socket ssh`
   et `sudo journalctl -u ssh -e`.
6. Redémarre si Ubuntu le demande, puis reconnecte-toi :

   ```
   [ -f /var/run/reboot-required ] && sudo reboot
   ```

**Si SSH ne répond plus** : d'abord la console KVM, avec `david` et son mot de passe (mêmes commandes qu'au point 5, puis
`sudo dpkg --configure -a`). Si le système ne démarre plus, le mode rescue de l'espace client. Sinon, réinstalle le VPS en
**Ubuntu 24.04** (étape 17) : à ce stade, il n'y a rien à perdre.

### Étape 4. Le code

Toujours en tant que `david` :

```
sudo install -d -o david -g david /srv/mcplain
git clone https://github.com/DavidLengelle/mcplain.git /srv/mcplain
cd /srv/mcplain
```

Clone public en HTTPS, sans jeton.

### Étape 5. SSH par clé seulement

```
sudo install -m 644 /srv/mcplain/deploy/server/sshd-mcplain.conf /etc/ssh/sshd_config.d/00-mcplain.conf
sudo sshd -t && sudo systemctl restart ssh
```

Le nom `00-` passe avant `50-cloud-init.conf` : pour sshd, la première valeur lue gagne.

**Sans fermer ta session**, depuis un autre terminal du PC :

```
ssh mcplain-essai true && echo "david OK"
ssh -o User=ubuntu mcplain-essai true
ssh -o PubkeyAuthentication=no mcplain-essai true
```

**Tu dois voir** `david OK`, puis deux refus `Permission denied`. Ensuite, verrouille le compte `ubuntu` :

```
sudo usermod --lock --expiredate 1 ubuntu
```

⚠ Si `sshd -t` signale une erreur, ne redémarre pas SSH : corrige d'abord. Une erreur ici peut te fermer la porte du serveur.
Il resterait la console KVM de l'espace client, puis la réinstallation du VPS.

### Étape 6. Le pare-feu

```
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw limit OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
sudo ufw status verbose
```

**Tu dois voir** `Status: active` et seulement OpenSSH, 80/tcp et 443/tcp.

**Attention** : Docker contourne ufw pour les ports qu'il publie. C'est sans danger ici, car seul Caddy publie des ports
(80 et 443, voulus publics). Umami et Mailpit sont sur `127.0.0.1` seulement, ce qu'un test et `check-server.sh` vérifient.

### Étape 7. Mises à jour automatiques et redémarrage à 04:30

```
sudo apt install -y unattended-upgrades
sudo dpkg-reconfigure -f noninteractive unattended-upgrades
sudo install -m 644 /srv/mcplain/deploy/server/unattended-reboot.conf /etc/apt/apt.conf.d/52mcplain-reboot
apt-config dump | grep -E 'Periodic::Unattended-Upgrade|Automatic-Reboot'
```

**Tu dois voir** `APT::Periodic::Unattended-Upgrade "1";`, `Automatic-Reboot "true";` et `Automatic-Reboot-Time "04:30";`.

Le serveur redémarre seul à 04:30 (heure UTC du serveur) si une mise à jour de sécurité l'exige, après la sauvegarde de
03:15. Chaque service permanent a `restart: unless-stopped` (vérifié par un test) ; `check-server.sh` contrôle la pile après
le redémarrage. Docker vient du dépôt de Docker : il ne se met pas à jour tout seul. C'est toi qui le fais (section 9).

### Étape 8. L'heure (NTP) et AppArmor

```
timedatectl
sudo aa-status | head -3
```

**Tu dois voir** `System clock synchronized: yes`, `NTP service: active` et `apparmor module is loaded.`.

Sinon : `sudo timedatectl set-ntp true`. Le code TOTP de la double authentification dépend de l'heure : un serveur décalé de
plus de 30 secondes refuse les bons codes. AppArmor ne doit jamais être désactivé.

### Étape 9. Le fichier d'échange (swap) de 2 Go

```
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
swapon --show
```

**Tu dois voir** `/swapfile file 2G`. Mesure du 4 décembre 2026 : la construction des images prend environ 1,6 Go de mémoire,
et la pile environ 0,8 Go, plus 1 Go par atelier (2 en parallèle). Le swap est une sécurité.

### Étape 10. Docker, depuis le dépôt officiel

```
sudo apt-get install -y ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
gpg --show-keys --with-fingerprint /etc/apt/keyrings/docker.asc
```

**Tu dois voir** l'empreinte `9DC8 5822 9FC7 DD38 854A  E2D8 8D81 803C 0EBF CD88`. Si elle est différente, **arrête-toi**.

```
sudo tee /etc/apt/sources.list.d/docker.sources > /dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Signed-By: /etc/apt/keyrings/docker.asc
EOF
sudo apt-get update
apt-cache policy docker-ce | head -3
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo install -m 644 /srv/mcplain/deploy/server/daemon.json /etc/docker/daemon.json
sudo systemctl restart docker
sudo usermod -aG docker david
```

Déconnecte-toi puis reconnecte-toi (pour le groupe `docker`), puis :

```
docker version --format '{{.Server.Version}}'
docker compose version
docker info --format '{{json .SecurityOptions}}'
```

**Tu dois voir** Docker 29.x (29.10.1 le 4 décembre 2026), Compose 5.x, et `apparmor` et `seccomp` dans la dernière ligne.
Note les versions installées dans ton carnet.

`daemon.json` garde les journaux en rotation (3 fichiers de 10 Mo par conteneur) et coupe le `userland-proxy` (aucun petit
programme ne relaie les ports publiés à la place des règles du noyau).

Le groupe `docker` donne autant de pouvoir que root. Seul `david` y est.

### Étape 11. Les dossiers et la clé publique des sauvegardes

```
sudo apt install -y age
sudo install -d -m 755 /etc/mcplain
echo 'age1...ta clé publique de l étape 2 du PC...' | sudo tee /etc/mcplain/backup-recipient.txt
sudo install -d -m 750 -o root -g david /var/backups/mcplain
sudo install -d -m 755 -o 10002 -g 10002 /srv/mcplain-jobs
```

Remplace la ligne `age1...` par ta vraie clé publique (elle commence par `age1`). **Jamais** la clé privée.

### Étape 12. Le fichier .env

```
cd /srv/mcplain
cp deploy/env/rehearsal.env.example .env && chmod 600 .env
sed -i "s/^DOCKER_GID=.*/DOCKER_GID=$(getent group docker | cut -d: -f3)/" .env
scripts/init-secrets.sh --production
```

**Tu dois voir** neuf lignes `init-secrets: added ...`, sans aucune valeur. `--production` n'ajoute ni le compte de banc ni le
profil `dev`, et refuse `MCPLAIN_ALLOW_BENCH_ROLE=true`.

Puis recopie dans ton gestionnaire de mots de passe les secrets de la section 11 :

```
grep -E '^(BETTER_AUTH_SECRET|MCPLAIN_UMAMI_TWO_FACTOR_KEY|MCPLAIN_UMAMI_APP_SECRET)=' .env
clear
```

En répétition, laisse `MCPLAIN_ANTHROPIC_API_KEY` **vide** (notice de secours, 0 jeton) : `deploy.sh` refuse une clé sur un
domaine `essai.`.

### Étape 13. Le premier déploiement

Sur ton PC, choisis le commit : le dernier de `main` dont la CI est verte (onglet Actions de GitHub, ou le bilan de Claude).
Il faut l'identifiant complet (40 caractères) :

```
git -C ~/mcplain fetch origin && git -C ~/mcplain log -1 --format=%H origin/main
```

Sur le serveur :

```
cd /srv/mcplain
deploy/server/deploy.sh <le sha complet>
```

Le script :

1. contrôle `.env` (droits 600, surcouche, domaine, pas de rôle bench, pas de clé IA en répétition), NTP, AppArmor ;
2. vérifie que le commit est sur `main` et que sa CI le permet, par l'API publique de GitHub (règles exactes : section 9). Un
   banc planifié rouge demande de taper `bench-red` ;
3. te montre le commit actuel et le nouveau, puis **demande `yes`** ;
4. sauvegarde (rien au premier déploiement : pas encore de base) ;
5. passe sur le commit, construit les images (5 à 10 minutes la première fois) ;
6. démarre la pile (`migrate` passe d'abord) ;
7. contrôle : `https://<domaine>/api/health`, la page d'accueil, `http://` qui mène à `https://` (308), `/umami/api/websites`
   en 404, seul Caddy publie des ports, AppArmor sur l'API, aucun compte `bench`, `mcplain_app` sans CREATEDB. Le premier
   contrôle est réessayé pendant 3 minutes au plus, le temps que Caddy obtienne son certificat.

**Tu dois voir** `deploy: done: <sha> runs on https://essai.mcplain.dev`.

Si le script s'arrête sur `does not answer after 3 minutes`, vérifie dans cet ordre : le DNS (`getent hosts essai.mcplain.dev`
donne l'IPv4 du VPS), puis `docker compose logs caddy`.

**Le certificat est un vrai, dès la répétition.** L'autorité de test de Let's Encrypt ne sert à rien ici : tout le domaine
`.dev` est inscrit d'avance dans les navigateurs comme « HTTPS obligatoire » (HSTS préchargé). Face à un certificat de test, le
navigateur bloque la page **sans bouton pour continuer**.

⚠ Let's Encrypt donne au plus **5 certificats identiques par 7 jours** (même liste de noms), puis un nouveau toutes les 34 heures
environ, [sans dérogation possible](https://letsencrypt.org/docs/rate-limits/). Caddy garde son certificat dans son volume : **ne
supprime pas le volume de Caddy** (jamais `docker compose down -v` sur le serveur). Chaque réinstallation du VPS efface ce volume et
consomme un certificat. `essai.mcplain.dev` et `mcplain.dev` ont chacun leur compteur : la répétition n'use pas celui de la
production.

### Étape 14. Umami, puis ton compte admin

```
scripts/umami-first-setup.sh
docker compose up -d web
```

Le script lit le domaine dans `.env`. Il vérifie que le tableau d'Umami n'écoute que sur `127.0.0.1`, et que le site
renvoie 404 sur les chemins cachés (en demandant au conteneur du site lui-même, car le site ne publie plus de port). Il
demande le nouveau mot de passe d'Umami sans l'afficher.

Ouvre ensuite les deux tunnels depuis ton PC (section 8). Dans le tableau d'Umami, active la double authentification
(Settings, puis Security) et range ses codes de secours.

Sur le site, crée ton compte. En répétition, l'e-mail de vérification arrive dans Mailpit (tunnel, `http://127.0.0.1:8025`).
Puis, sur le serveur :

```
scripts/make-admin.sh ton.adresse@exemple
```

Sur `/fr/account`, active la double authentification, **imprime les codes de secours** et range-les loin de ton téléphone.

### Étape 15. Les vérifications en ligne

```
sudo deploy/server/backup.sh daily
sudo install -m 644 deploy/server/systemd/mcplain-backup.service deploy/server/systemd/mcplain-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now mcplain-backup.timer
systemctl list-timers mcplain-backup.timer
sudo deploy/server/check-server.sh
```

**Tu dois voir** `backup: written /var/backups/mcplain/daily/...`, le minuteur à 03:15 UTC, puis `check-server: all OK`.

Puis, depuis ton PC, dans un navigateur :

- [ ] **Pages anglaises sans erreur de console** : ouvre `https://essai.mcplain.dev/` avec les outils du navigateur (F12, onglet
      Console), clique FR puis EN, ouvre `/privacy` et un rapport. Aucune ligne rouge. Fait le 4 décembre 2026 sur le poste de
      dev derrière Caddy en HTTPS : aucune erreur, `/en` mène à `/` en une seule redirection, sans boucle 307.
- [ ] **Une analyse marche** (par exemple `uvx mcp-server-time`). Si elle finit en gris avec une erreur de téléchargement,
      regarde `docker compose logs egress-fetch` : `could not be resolved` veut dire que Quad9 ne répond pas. Préviens Claude.
- [ ] **La durée d'une grosse analyse** : lance `npx -y @launchdarkly/mcp-server`, une seule fois, et attends le rapport. Puis,
      sur le serveur :

      ```
      docker compose exec -T postgres psql -U mcplain -d mcplain -c "SELECT finished_at - started_at AS duree, state, from_cache, input FROM analyses ORDER BY created_at DESC LIMIT 3"
      ```

      Repère, sur le poste de dev (décembre 2026) : 43 s quand elle est seule, 53 s dans le banc avec deux ateliers à la fois.
      La limite d'un atelier est de 120 s : après, l'analyse est arrêtée et finit en gris. Si `from_cache` vaut `t`, la mesure ne
      compte pas. **Si elle dépasse 90 s, on en reparle avant l'ouverture.** Note la durée ici : ____ s.
- [ ] **Deux visiteurs, deux compteurs** : ton PC et ton téléphone en 4G (sans compte) voient chacun leur propre compteur.
- [ ] **Les e-mails** (inscription, mot de passe oublié) arrivent dans Mailpit, avec des liens en `https://essai.mcplain.dev`.
- [ ] `curl -I http://essai.mcplain.dev/` répond `308` vers `https://`.

### Étape 16. Récupérer une sauvegarde et la tester

Sur ton PC (section 10) :

```
deploy/pc/fetch-backups.sh mcplain-essai
deploy/pc/restore-test.sh ~/mcplain-backups/mcplain-essai/daily/<la date>
```

**Tu dois voir** `restore-test: all OK`.

### Étape 17. Réinstaller l'OS

⚠ La réinstallation **efface tout** le disque : la base, les comptes, les sauvegardes du serveur, `.env` et le certificat. Rien
ne s'annule. Vérifie d'abord que l'étape 16 a fini par `restore-test: all OK`.

1. **DNS** : supprime l'enregistrement **A** `essai` dans la zone de `mcplain.dev`. Un nom qui reste pointerait vers la
   production.
2. **Espace client OVH**, page du VPS : **Réinstaller**, image Ubuntu (la même que pour la répétition, si elle a bien marché), avec
   la clé publique `~/.ssh/mcplain_ed25519.pub`.
3. **L'adresse** : à la fin, vérifie dans l'espace client que l'**IPv4 n'a pas changé**. La documentation d'OVH ne le promet pas.
   Si elle a changé, corrige les deux lignes `HostName` de `~/.ssh/config`.
4. **La clé d'hôte** : le système neuf a une clé neuve. Sur ton PC, oublie l'ancienne :

   ```
   ssh-keygen -f ~/.ssh/known_hosts_mcplain -R mcplain-essai
   ```

   **Tu dois voir** `known_hosts_mcplain updated.`. À la première connexion à `mcplain-prod`, SSH te demandera d'accepter la
   nouvelle clé : c'est normal, une seule fois.

Si tu refais une répétition plus tard, ou si tu réinstalles la production, oublie de la même façon le nom concerné.

## 7. La production (mcplain.dev)

Mêmes étapes que la répétition (section 6, à partir de l'étape 2), avec `mcplain-prod` à la place de `mcplain-essai` et ces
différences :

1. **Le serveur** : le même VPS, réinstallé à l'étape 17. Rien ne reste de la répétition : tu refais **toutes** les étapes, avec
   des secrets neufs. L'Anti-DDoS d'OVH est inclus : vérifie dans l'espace client qu'il est actif.
2. **Le DNS** : un enregistrement **A** `mcplain.dev` (la racine) vers l'IPv4. Aucun AAAA.
3. **Scaleway Transactional Email** (c'est toi) : le domaine `mcplain.dev` vérifié chez Scaleway (enregistrements SPF, DKIM
   et DMARC dans le DNS d'OVH), puis une clé d'API avec les droits Transactional Email.
4. **Le modèle** : `cp deploy/env/production.env.example .env`. Puis remplis **à la main, sur le serveur seulement** :
   - `MCPLAIN_SMTP_USER` : l'identifiant du projet Scaleway (Project ID) ;
   - `MCPLAIN_SMTP_PASSWORD` : la clé secrète de la clé d'API ;
   - `MCPLAIN_ADMIN_EMAIL` : ton adresse, pour les alertes ;
   - `MCPLAIN_ANTHROPIC_API_KEY` : une clé **distincte**, créée pour la production seulement, dans un espace de travail avec un
     plafond mensuel et une alerte à 80 % ;
   - `GITHUB_TOKEN` : section 12.

   Le facteur exige STARTTLS sur le port 587. Il refuse de démarrer avec un compte SMTP sans STARTTLS. `deploy.sh` refuse aussi
   un autre hôte, un autre port ou un compte vide.
5. **Mailpit** n'existe pas en production (profil `smtp` au lieu de `dev`). Le tunnel ne sert qu'à Umami.
6. **Avant d'ouvrir le site** : la petite passe de sécurité prévue à partir du 30 décembre 2026 (`docs/roadmap.fr.md`, « Prochaine
   étape »), installée avec `deploy.sh` (section 9). Puis relire `/privacy` sur le vrai domaine, double authentification de
   l'admin et d'Umami avec leurs codes de secours rangés, et vérifier qu'aucun compte `bench` n'existe (`deploy.sh` le contrôle).

## 8. Les tunnels SSH (Umami, Mailpit)

Depuis ton PC :

```
ssh -N -L 3200:127.0.0.1:3200 -L 8025:127.0.0.1:8025 mcplain-essai
```

Puis ouvre `http://127.0.0.1:3200` (Umami) et `http://127.0.0.1:8025` (Mailpit, répétition seulement). Ferme le tunnel avec
Ctrl+C. Pour la production : `ssh -N -L 3200:127.0.0.1:3200 mcplain-prod`. Jamais de port public pour ces deux tableaux.

## 9. La mise à jour

1. Sur ton PC : le sha complet d'un commit de `main` dont la CI est verte (le **dernier** commit d'un push : les autres n'ont pas
   de tests à eux).
2. Sur le serveur : `deploy/server/deploy.sh <sha>`. Il sauvegarde d'abord dans `predeploy/` (les 5 dernières), hors de la
   rotation de nuit.
3. `sudo deploy/server/check-server.sh`.

Le journal des déploiements est `~/mcplain-deploys.log` (date, sha, domaine).

### Ce que deploy.sh exige de la CI

`deploy/server/ci_check.py` lit l'API publique de GitHub, sans jeton, et décide :

| Ce qu'il lit | Décision |
| --- | --- |
| les tests du push : `engine`, `api`, `web`, `auth`, `postgres-roles`, `atelier-image` présents et verts, aucune autre tâche rouge | sinon, refus |
| le banc du **push** du commit : vert | rouge, annulé ou pas fini : refus |
| pas de banc de push (le commit ne touche que la doc) | il remonte jusqu'au commit le plus proche qui en a un. Ce banc doit être vert, sinon refus. Aucun trouvé : refus. Le script affiche quel commit a servi de preuve |
| le dernier banc **planifié** ou **lancé à la main** depuis ce commit de preuve est rouge | gros avertissement avec la date et le lien, puis il faut taper `bench-red` |
| Dependabot | jamais lu |
| GitHub injoignable, réponse illisible, ou total annoncé différent de ce qui a été lu | refus |

Pourquoi un traitement à part pour le banc planifié : il analyse chaque lundi les **dernières versions** de paquets extérieurs. Il
peut donc devenir rouge sans que notre code ait changé, et bloquer un retour arrière urgent. Lis toujours le résumé du run avant de
taper `bench-red`. Un banc de push annulé par un autre se relance sur GitHub : onglet Actions, le run, **Re-run jobs**.

Sans jeton, GitHub accepte 60 lectures par heure depuis une adresse. Un déploiement en prend trois ou quatre.

**Docker lui-même** : une fois par mois, `sudo apt update && sudo apt install --only-upgrade docker-ce docker-ce-cli
containerd.io docker-buildx-plugin docker-compose-plugin`, puis `sudo deploy/server/check-server.sh`. Les conteneurs
redémarrent avec Docker.

### Revenir en arrière

`deploy.sh` est celui du commit **installé**. Après un retour à un commit d'avant le 23 décembre 2026, c'est l'ancien script qui
revient : il refuse dès qu'un seul contrôle est rouge, même un banc planifié.

- **Sans migration** entre les deux commits : `deploy/server/deploy.sh <le sha précédent>` (il est dans `~/mcplain-deploys.log`).
- **Avec une migration** (`deploy.sh` l'annonce par `WARNING: this commit changes the migrations`) : l'ancien code ne sait pas
  lire la nouvelle base. Dans cet ordre :

  ```
  cd /srv/mcplain
  git -c advice.detachedHead=false checkout --detach <le sha précédent>
  docker compose --profile atelier build atelier && docker compose build
  sudo deploy/server/restore.sh /var/backups/mcplain/predeploy/<la sauvegarde de ce déploiement>
  sudo deploy/server/check-server.sh
  ```

  ⚠ Tout ce qui a été écrit entre le déploiement et le retour arrière est perdu (comptes, analyses, signalements).

## 10. Sauvegarde et restauration

### Ce qui est sauvegardé

Chaque nuit vers 03:15 UTC, le minuteur `mcplain-backup.timer` lance `deploy/server/backup.sh daily`. Il écrit un dossier
`/var/backups/mcplain/daily/<date>/` avec :

| Fichier | Contenu |
| --- | --- |
| `mcplain.dump.age` | `pg_dump --create` de la base `mcplain`, chiffré |
| `umami.dump.age` | `pg_dump --create` de la base `umami`, chiffré |
| `roles.sql.age` | `pg_dumpall --roles-only --no-role-passwords`, chiffré |
| `commit.txt` | le commit qui tournait |
| `SHA256SUMS` | les empreintes des quatre fichiers |

- **Chiffrement** : age, pour ta clé publique (`/etc/mcplain/backup-recipient.txt`). La clé privée n'est jamais sur le
  serveur : même root ne peut pas relire une sauvegarde.
- **`--create`** garde le propriétaire de chaque base et ses droits de connexion (migration `0012` : seuls les trois rôles de
  MCPlain entrent dans `mcplain`, seul `umami` dans `umami`). Sans `--create`, ces droits seraient perdus à la restauration.
- **Rétention** : 7 nuits dans `daily/`, 4 dimanches copiés dans `weekly/`, les 5 derniers déploiements dans `predeploy/`.
  Les plus anciennes sont effacées automatiquement : c'est la règle choisie, pas une erreur.

### Récupérer les sauvegardes sur ton PC (une fois par semaine)

```
deploy/pc/fetch-backups.sh mcplain-prod
```

Il copie par SSH ce qui manque dans `~/mcplain-backups/mcplain-prod/`. Il n'efface rien et ne remplace rien. WSL ne lance pas
cron de façon fiable : mets un rappel dans ton agenda.

### Le test de restauration (sur ton PC)

```
deploy/pc/restore-test.sh ~/mcplain-backups/mcplain-prod/daily/<la date>
```

Il ouvre la sauvegarde dans un PostgreSQL jetable (la même image épinglée, sans réseau), puis vérifie :

- la version Alembic, égale à la dernière migration **du commit de la sauvegarde** (il lit `commit.txt`, donc `git fetch`
  d'abord) ;
- les droits de connexion entre les deux bases ;
- le propriétaire du schéma `auth` (le guichet) ;
- les quatre rôles de service, revenus **sans mot de passe**.

Il affiche aussi le nombre de lignes des tables principales (analyses, notices, signalements, comptes, sessions, double
authentification, visites d'Umami), puis il supprime tout.

**Tu dois voir** `restore-test: all OK`. Fais-le au moins une fois par mois, et après chaque nouvelle migration.

### Comment les rôles retrouvent leur mot de passe

La sauvegarde des rôles est faite avec `pg_dumpall --no-role-passwords` : aucune empreinte de mot de passe ne quitte le
serveur. Après une restauration, les rôles `mcplain_app`, `mcplain_guichet`, `mcplain_facteur` et `umami` existent, mais **sans
mot de passe**. Personne ne peut s'y connecter.

C'est `migrate` qui leur rend leur mot de passe. À chaque passage, il lit les mots de passe de `.env`
(`MCPLAIN_APP_DB_PASSWORD`, `MCPLAIN_GUICHET_DB_PASSWORD`, `MCPLAIN_FACTEUR_DB_PASSWORD`, `MCPLAIN_UMAMI_DB_PASSWORD`). Il
les donne aux rôles (`set_role_passwords` et `prepare_umami` de `api/src/mcplain_api/migrate.py`) et retire CREATEDB à
`mcplain_app`. `restore.sh` lance `docker compose run --rm migrate` juste après la restauration.

Le rôle propriétaire `mcplain` garde le mot de passe de `POSTGRES_PASSWORD` : il est fixé à la création du volume de
PostgreSQL, pas par la sauvegarde.

Conséquence : sur un **nouveau** serveur, tu peux tirer de nouveaux mots de passe de rôles avec `init-secrets.sh`. Seuls les
secrets de la section 11 doivent être les **anciens**.

### Restaurer sur le serveur

```
sudo deploy/server/restore.sh /var/backups/mcplain/<daily|weekly|predeploy>/<la date>
```

Le script :

1. vérifie `SHA256SUMS` ;
2. te montre le commit de la sauvegarde et celui du serveur ;
3. te demande de **taper le domaine** ;
4. te demande de coller la clé privée age, sans l'afficher. Elle est gardée en mémoire (`/dev/shm`) et effacée à la fin ;
5. arrête la pile sauf PostgreSQL ;
6. recrée les rôles (des erreurs `already exists` sont normales), puis **remplace** les deux bases ;
7. relance `migrate`, puis la pile.

⚠ Les deux bases sont remplacées : tout ce qui est plus récent que la sauvegarde est perdu.

**Sur un serveur neuf** : durcis-le (section 6, étapes 2 à 11), remets les secrets de la section 11 dans `.env`, déploie le
commit de `commit.txt`, copie le dossier de sauvegarde dans `/var/backups/mcplain/`, puis lance `restore.sh`.

## 11. Les secrets à garder hors du serveur

Recopie-les dans ton gestionnaire de mots de passe **dès leur création**. Sans les quatre premiers, une base restaurée est
inutilisable ou abîmée.

| Secret | Sans lui |
| --- | --- |
| la clé privée age (`backup-identity.txt`) | **toutes** les sauvegardes sont illisibles |
| `BETTER_AUTH_SECRET` | plus aucune double authentification ne marche (les secrets TOTP et les codes de secours sont chiffrés avec lui), toutes les sessions tombent |
| `MCPLAIN_UMAMI_TWO_FACTOR_KEY` | la double authentification d'Umami ne marche plus |
| `MCPLAIN_UMAMI_APP_SECRET` | les sessions et les jetons d'Umami sont perdus |
| les codes de secours de ton compte admin et d'Umami | seul `scripts/reset-admin-2fa.sh` sur le serveur te rend la main |
| la phrase de passe de `~/.ssh/mcplain_ed25519` et le mot de passe `sudo` de `david` | plus d'accès au serveur |

Ceux-ci se refont, mais les garder fait gagner du temps : `MCPLAIN_SMTP_USER` et `MCPLAIN_SMTP_PASSWORD` (Scaleway),
`MCPLAIN_ANTHROPIC_API_KEY` (console Anthropic), `GITHUB_TOKEN`, et les mots de passe des rôles (redonnés par `migrate`). La
clé ALTCHA et les sels du jour se recréent seuls.

## 12. Le jeton GitHub du serveur

Sans jeton, l'API de GitHub limite le chef d'atelier à 60 appels par heure ; avec un jeton, 5 000.

1. Sur GitHub : Settings, Developer settings, Personal access tokens, **Fine-grained tokens**, Generate new token.
2. Nom : `mcplain-<domaine>`. Expiration : un an au plus (mets un rappel). Repository access : **Public repositories**.
   Permissions : **aucune**.
3. Sur le serveur seulement : `nano /srv/mcplain/.env`, ligne `GITHUB_TOKEN=...`, puis `docker compose up -d dispatcher`.

Il n'entre jamais dans le dépôt ni dans un message à Claude. Un jeton par serveur.

## 13. Les tests

- `cd api && uv run pytest tests/test_deploy.py` vérifie, sur la configuration fusionnée des deux cibles (avec de faux
  secrets) :
  - seul Caddy publie des ports (80 et 443), Umami et Mailpit sur `127.0.0.1` ;
  - chaque secret n'atteint que ses services (la clé Anthropic : le rédacteur seul) ;
  - le socket dans le chef seul ;
  - les réseaux internes, un client par relais, des listes de relais égales à celles du code ;
  - les réglages forcés (2 relais, pas de banc même si `.env` dit `true`, pas de CREATEDB, URL publique en `https://`) ;
  - STARTTLS vers Scaleway en production ;
  - `restart` sur chaque service permanent, et les images épinglées ;
  - les modèles sans secret, le Caddyfile, les scripts (`set -euo pipefail`, `bash -n`) ;
  - l'ordre de `deploy.sh` (CI, confirmation, sauvegarde, puis checkout), et `init-secrets.sh --production` ;
  - la vraie autorité de certificats dans les deux modèles, et une clé d'hôte par nom dans le modèle SSH.
- `cd api && uv run pytest tests/test_deploy_ci.py` vérifie la décision de `ci_check.py` avec de fausses réponses de GitHub, sans
  réseau : par exemple, un commit de doc posé sur un commit de code au banc rouge est refusé.
- `cd api && uv run pytest -m docker tests/test_deploy.py` : `caddy validate` et `nginx -t` dans les images épinglées.
- `cd api && uv run pytest tests/test_facteur_tls.py` : un faux serveur SMTP avec de vrais certificats (créés par openssl
  pendant le test) prouve que :
  - le facteur refuse de démarrer avec un compte et sans STARTTLS ;
  - sans STARTTLS proposé par le serveur, il s'arrête, sans repli en clair ;
  - un certificat inconnu ou fait pour un autre nom l'arrête avant `AUTH` et `MAIL` ;
  - avec le bon certificat, `AUTH` et le message passent après STARTTLS seulement.
- `cd api && uv run pytest -m postgres tests/test_roles.py` : `migrate` retire CREATEDB à `mcplain_app` par défaut.
- `docker compose config` est valide pour la pile de dev et pour les deux cibles. La pile de dev ne change pas.

Les scripts de serveur et de sauvegarde ne sont jamais lancés par Claude : seulement relus et vérifiés par ces tests. La
méthode de sauvegarde (`pg_dump --create`, puis `pg_restore --create` dans un PostgreSQL jetable) a été essayée à la main sur
le poste de dev le 4 décembre 2026 : les droits de connexion, le propriétaire du schéma `auth` et les rôles sans mot de passe
étaient au rendez-vous.
