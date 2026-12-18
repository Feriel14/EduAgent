<<<<<<< HEAD
# EduAgent — Full-stack MVP (Python + HTML/CSS)

Plateforme d'IA agentique adaptative et explicable pour le tutorat intelligent
en mathématiques (primaire, MVP grades 3–4, arithmétique).

Implémentation complète — backend **et** frontend — en un seul service
Python : FastAPI sert à la fois l'API JSON (`/student/*`, `/teacher/*`) et
les pages HTML server-rendered via Jinja2 (`api/templates/`) avec du
CSS pur (`api/static/css/`) et un peu de JavaScript vanille pour la boucle
de tutorat en direct (`api/static/js/student.js`). Pas de Next.js, pas de
build step séparé : un seul `uvicorn api.main:app` sert tout.

## Refonte visuelle et nouvelles fonctionnalités (v3)

**Identité visuelle** — refondue selon une référence fournie ("Intelly") :
sidebar sombre flottante, fond crème, cartes pastel arrondies (jaune,
rose, sauge, bleu), typographie Plus Jakarta Sans + Inter. Une seule
identité visuelle cohérente pour l'espace élève ET enseignant plutôt que
deux thèmes divergents — voir `api/templates/shell.html` (sidebar +
topbar partagés) et `api/static/css/app.css` (design tokens).

**Devoirs / liste de tâches** (`api/tasks_router.py`) : l'enseignant
ajoute des devoirs manuellement à un élève, ou génère jusqu'à 3
suggestions IA basées sur les points faibles RÉELS de l'élève (jamais
inventés — `student/recommendations.py::suggest_homework_tasks`, qui
suit le même principe que le reste de l'application : la décision QUOI
recommander vient de données déterministes (BKT), le LLM ne fait que
formuler une phrase encourageante, avec repli déterministe si le LLM
échoue). L'élève voit tous ses devoirs (enseignant + IA + les siens),
peut ajouter les siens, et les cocher comme terminés.

**Planning de révision** (`api/planner_router.py`) : l'élève organise son
temps de révision sur une grille hebdomadaire, manuellement ou via une
suggestion IA (`suggest_study_plan`, fonction PURE et déterministe — la
répartition du temps sur les points faibles ne dépend d'aucun appel LLM,
seule la phrase d'accompagnement l'est, en best-effort). Régénérer la
suggestion IA remplace les anciens créneaux IA sans toucher aux créneaux
ajoutés manuellement par l'élève.

**Profils** (`api/profile_router.py`) : élève et enseignant peuvent
éditer leurs informations et uploader une photo de profil (validée en
type/taille, stockée sous `api/static/uploads/`). Le profil élève reste
volontairement minimal (pseudonyme + sujet préféré) — cohérent avec le
principe "pas de PII" déjà en place (`username` de connexion jamais
exposé, seul `display_alias` l'est).


## Deux identités visuelles, une seule raison

L'espace élève et l'espace enseignant s'adressent à des publics
radicalement différents (enfants de 8-10 ans vs enseignants analysant des
données), donc à deux systèmes de design distincts plutôt qu'un thème
générique :

- **Espace Élève** (`/eleve`) — palette "cahier du matin" (crème, corail,
  sarcelle), typographie ronde et ludique (Fredoka/Nunito), un tuteur-renard
  en SVG qui change d'expression selon le ton pédagogique décidé par le
  backend, anneaux de maîtrise dessinés en SVG plutôt que des barres de
  progression génériques.
- **Espace Enseignant** (`/enseignant`) — palette analytique froide
  (slate/indigo), typographie géométrique (Space Grotesk/Inter/IBM Plex
  Mono), tableaux de données denses, carte de chaleur de maîtrise par
  topic.

## Boucle pédagogique

```
OBSERVE → PROFILE → PLAN → GENERATE → TUTOR → ASSESS → EXPLAIN → ADAPT
```

Réalisée par un `StateGraph` LangGraph (`langgraph_orchestrator.py`) à
point d'entrée conditionnel — voir le docstring en tête de ce fichier pour
la justification de la répartition présentation/évaluation sur deux
invocations (contrainte réelle d'une API HTTP request/response).

## Curriculum et génération d'exercices

Le catalogue de topics vit entièrement dans `core/curriculum.py` — c'est
la SEULE source de vérité pour ce qui est enseigné, à quel niveau, et
dans quel ordre.

**15 topics, 2 domaines, grades 1 à 6 (CP à CM2) :**

| Domaine | Topics |
|---|---|
| Nombres et calculs | addition simple/posée, soustraction simple/avec retenue, tables de multiplication, multiplication posée, division euclidienne/avec reste, fractions de même dénominateur, nombres décimaux (addition/multiplication), pourcentages |
| Mesures et géométrie | périmètre et aire d'un rectangle, conversions d'unités de longueur |

**Génération basée sur le niveau de classe** : à l'inscription, un élève
démarre au premier topic de la séquence éligible pour son `grade_level`
(`core.curriculum.initial_topic_for_grade`) — un CP commence à l'addition
simple, un CM2 démarre bien plus loin dans la séquence. Une fois un topic
maîtrisé (P(known) ≥ 0.95), l'élève progresse automatiquement au topic
suivant (`enseignant.agent2.plan_next_objective` +
`core.curriculum.next_topic_after_mastery`) — sans plafond artificiel à
son niveau d'inscription : un élève qui apprend vite continue à avancer
dans le curriculum plutôt que d'être bloqué à son grade de départ.

Le LLM ne choisit ni le topic ni le niveau de difficulté : ces deux
paramètres viennent de l'état pédagogique. Le prompt système est
construit dynamiquement à partir du `generation_guidance` du topic
(`student/exercices_generator.py`), qui précise les plages de valeurs
attendues et le format exact de `problem_expression` — c'est ce qui
permet d'étendre la catégorisation à des domaines comme les fractions,
décimaux, pourcentages ou la géométrie SANS jamais affaiblir la
validation symbolique : même un exercice à habillage "périmètre d'un
rectangle" reste, sous le capot, une expression arithmétique pure
(`2*(longueur+largeur)`) vérifiable exactement par SymPy
(`core/validators.py`), avec un template de repli garanti correct pour
chacun des 15 topics si le LLM échoue.

Ajouter un topic ne touche qu'à deux fichiers : une entrée
`TopicDefinition` dans `core/curriculum.py` (avec sa consigne de
génération) et un template de repli correspondant dans
`core/validators.py` (`TEMPLATE_BANK`) — un test (`tests/test_validators.
py::test_every_curriculum_topic_has_a_template`) échoue explicitement si
l'un des deux est oublié.

## Démarrage rapide

### Avec Docker (recommandé)

```bash
cp .env.example .env
docker compose up --build
```

L'application complète est disponible sur `http://localhost:8000` :

| Route | Contenu |
|---|---|
| `/` | Accueil — sélecteur de rôle |
| `/eleve/inscription`, `/eleve/connexion` | Inscription / connexion élève (nécessite un code de classe) |
| `/eleve` | Espace élève — tutorat en direct (connexion requise) |
| `/enseignant/inscription`, `/enseignant/connexion` | Inscription / connexion enseignant |
| `/enseignant` | Mes classes — liste + création de classe (connexion requise) |
| `/enseignant/eleves` | Tous mes élèves, toutes classes confondues |
| `/enseignant/classe/{class_id}` | Tableau de bord d'une classe |
| `/enseignant/classe/{class_id}/recommandations` | Recommandations (Agent2) |
| `/enseignant/eleve/{student_id}` | Détail élève + traçabilité XAI |
| `/enseignant/eleve/{student_id}/taches` | Devoirs de l'élève (ajout manuel + suggestions IA) |
| `/eleve/taches` | Mes devoirs (élève) |
| `/eleve/planning` | Mon planning de révision (élève) |
| `/enseignant/profil`, `/eleve/profil` | Profil (informations + photo) |
| `/docs` | Documentation interactive de l'API JSON |
| `/health` | Healthcheck |

## Comptes et inscription

- **Enseignant** : s'inscrit avec email + mot de passe, crée une ou
  plusieurs classes depuis `/enseignant`. Chaque classe génère un
  **code de classe** court (ex. `MATH-7K3Q`) à communiquer aux élèves.
- **Élève** : s'inscrit avec un nom d'utilisateur + mot de passe + un
  pseudonyme (`display_alias`, ce que voit l'enseignant) + le code de
  classe reçu de l'enseignant. Le nom d'utilisateur ne sert qu'à la
  connexion et n'est **jamais** affiché côté enseignant.
- Sessions : cookies httpOnly signés (JWT, 12h), deux espaces de session
  strictement séparés (`eduagent_student_session` / `eduagent_teacher_session`)
  — un jeton élève n'est jamais accepté sur une route enseignante.
- Autorisation : un enseignant ne peut consulter que les classes/élèves
  qu'il a créés (`infrastructure/auth_repository.py:class_belongs_to_teacher`),
  vérifié à chaque requête — testé explicitement (voir limitations plus bas).

### En local (sans Docker)

```bash
pip install -e ".[dev]"
uvicorn api.main:app --reload
```

C'est tout — par défaut l'application utilise SQLite (fichier
`eduagent_dev.db`, créé automatiquement), donc **aucun serveur de base de
données à installer ou démarrer** pour un premier essai. Pour utiliser
PostgreSQL à la place (recommandé en production), copiez `.env.example`
vers `.env` et suivez les instructions qui s'y trouvent.

### Tests

```bash
pytest -v
```

Tests inclus : `tests/test_bkt.py` (convergence, bornes, immutabilité)
et `tests/test_validators.py` (validation symbolique, rejet d'injection
de code, fallback template bank).

## Dépannage — erreur "column X does not exist"

Ce projet n'a pas encore Alembic (voir limitations plus bas) :
`infrastructure.db.init_models()` crée les tables manquantes au démarrage
mais **n'altère jamais une table déjà existante**. Si vous avez modifié
un modèle (`infrastructure/models.py`) — ou si vous mettez à jour vers
une nouvelle version d'EduAgent qui a changé le schéma — votre base de
développement locale peut se retrouver avec une table "en retard" par
rapport au code, provoquant une erreur du type :

```
sqlalchemy.exc.ProgrammingError: column students.username does not exist
```

En développement, la base ne contient que des données de test : le plus
simple est de la réinitialiser entièrement.

```bash
python -m scripts.reset_dev_db
```

Ce script DROP puis recrée toutes les tables EduAgent depuis les modèles
actuels. Il refuse de s'exécuter si `EDUAGENT_ENV` n'est pas
`development`, par sécurité. Alternative manuelle via `psql` :
```sql
DROP DATABASE eduagent;
CREATE DATABASE eduagent;
```
puis redémarrez l'application (`init_models()` recréera les tables au
prochain démarrage).

## Fournisseur LLM

Le générateur d'exercices et l'agent d'évaluation appellent un LLM pour
la formulation (jamais pour le calcul — voir `core/validators.py`).
Deux fournisseurs sont supportés, sélectionnés via une seule variable
d'environnement :

```bash
# .env — choisir l'un ou l'autre
EDUAGENT_LLM_PROVIDER=groq     # cloud, nécessite EDUAGENT_GROQ_API_KEY
EDUAGENT_LLM_PROVIDER=ollama   # local, nécessite qu'Ollama tourne
```

**Groq** (par défaut) : créez une clé sur
[console.groq.com/keys](https://console.groq.com/keys), renseignez
`EDUAGENT_GROQ_API_KEY`. Les IDs de modèles Groq sont dépréciés
régulièrement — si l'API renvoie une erreur "model not found", vérifiez
le catalogue actuel sur
[console.groq.com/docs/models](https://console.groq.com/docs/models) et
ajustez `EDUAGENT_GROQ_MODEL_CRITICAL`/`_NON_CRITICAL`.

**Ollama** : installez [ollama.com](https://ollama.com), lancez
`ollama serve`, puis téléchargez les modèles utilisés :
```bash
ollama pull llama3.1:70b   # modèle "critical" par défaut
ollama pull llama3.1:8b    # modèle "non_critical" par défaut
```
Si l'API tourne dans Docker et Ollama sur la machine hôte, gardez
`EDUAGENT_OLLAMA_BASE_URL=http://host.docker.internal:11434` (déjà la
valeur par défaut dans `docker-compose.yml`, avec l'`extra_hosts`
nécessaire pour que ce nom résolve correctement sous Linux).

Si le LLM échoue (timeout, clé invalide, Ollama non démarré) ou renvoie
un exercice qui ne passe pas la validation symbolique après
`GENERATOR_MAX_RETRIES` tentatives, le système bascule automatiquement
sur la banque de templates pré-validés (`core/validators.py`) — jamais
d'exercice mathématiquement incorrect envoyé à l'élève, quel que soit le
fournisseur.

## Architecture

Voir `EduAgent-Architect-System-Prompt.md` section 3–5 pour le détail
complet. Résumé :

- `core/` — domaine pur, sans dépendance externe : `state.py`
  (`LearnerState` immuable), `bkt.py` (BKT déterministe), `curriculum.py`
  (taxonomie des topics, progression, sélection par niveau),
  `validators.py` (Zero Math Hallucination Policy via SymPy + banque de
  templates), `security.py` (bcrypt + JWT), `xai.py` (explications
  bi-niveau trace-based), `event_log.py` (traçabilité auditable),
  `config.py`, `exceptions.py`.
- `student/` — Tutor, Exercise Generator, Assessment.
- `enseignant/` — Dashboard (Agent1), Recommender (Agent2), agrégation
  sans PII.
- `infrastructure/` — adapters SQLAlchemy 2.0 async, client LLM
  (httpx + retry), DB session.
- `api/main.py` — FastAPI app (lifespan, CORS, routers, montage de `/static`).
- `api/web_router.py` — routes HTML server-rendered (réutilise `enseignant/agent1.py`
  et `agent2.py`, ne duplique aucune logique métier).
- `api/templates/` — templates Jinja2 (`base.html` + une page par route).
- `api/static/css/` — `base.css` (commun), `landing.css`, `student.css`,
  `teacher.css` (deux systèmes de design distincts, voir plus haut).
- `api/static/js/student.js` — boucle de tutorat côté client (vanilla JS,
  aucune dépendance) : appelle `/student/tutor` et `/student/assessment/{id}`.
- `langgraph_orchestrator.py` — câblage du `StateGraph`.

## Principes non négociables (implémentés)

| Principe | Où |
|---|---|
| Zero Math Hallucination | `core/validators.py` : SymPy (comparaison exacte via `rational=True`, y compris décimaux/fractions) + allowlist anti-injection + fallback template garanti pour chacun des 15 topics du curriculum |
| BKT déterministe | `core/bkt.py` : fonctions pures, testées, jamais appelées par le LLM |
| Génération basée sur le niveau | `core/curriculum.py` : le LLM ne choisit ni le topic ni la difficulté, seulement la formulation, contrainte par `generation_guidance` |
| XAI trace-based | `core/xai.py` : lève `XAIFidelityError` si `session_history` est vide, jamais de rationalisation post-hoc ; traces persistées en base (`event_log_entries`), visibles côté enseignant |
| État immuable | `core/state.py` : `LearnerState.with_event()`, aucune mutation en place |
| Séparation des domaines | Aucun import de `student/` dans `enseignant/` ou inversement ; communication via `core/state.py` uniquement |
| Pas de PII | `enseignant/schemas.py` : `display_alias` uniquement, jamais le nom réel ni le nom d'utilisateur de connexion |
| Autorisation par propriétaire | Un enseignant ne voit que ses propres classes/élèves (vérifié en base à chaque requête, pas seulement côté UI) |

## Limitations connues du MVP

- Le cache de session élève (`student/router.py`) est en mémoire
  process-local ; à migrer vers Redis avant tout déploiement multi-worker.
- `mastery_delta` dans `AssessmentResponse` est simplifié (0.0 par défaut)
  faute de conserver l'historique complet des snapshots côté API — le
  delta réel est cependant bien tracé dans `EventTrace.reason_trace`.
- Alembic (migrations) n'est pas configuré ; `infrastructure.db.init_models()`
  crée les tables directement en développement uniquement.
- Le tutorat élève est en polling requête/réponse (fetch), pas en
  WebSockets temps réel — suffisant pour l'interaction tour-par-tour du
  MVP, mais à revoir si une latence "en train de taper" est souhaitée.
- Photos de profil stockées sur disque local (`api/static/uploads/`), pas
  de service de stockage externe (S3 etc.) — à revoir avant un
  déploiement multi-instance, où le disque ne serait pas partagé.
  Aucune analyse/modération d'image n'est effectuée sur les photos
  uploadées (validation limitée au type MIME et à la taille).
- Les pages d'authentification (`/eleve/connexion`, etc.) et la page
  d'accueil n'ont pas été portées vers le nouveau système de design
  `app.css`/`shell.html` — elles utilisent encore `landing.css` et les
  styles `.auth-*` hérités, déjà dans une palette proche mais pas
  strictement identique aux tokens de `app.css`.
- Authentification implémentée (bcrypt + JWT cookie httpOnly, comptes
  élève/enseignant réels, codes de classe), mais sans confirmation email,
  sans "mot de passe oublié", et sans limitation de tentatives de
  connexion (brute-force) — à durcir avant tout déploiement public.
- MLflow tracking : hors scope de cette itération (voir section 13,
  "Scope trop large pour un stage").
=======
# EduAgent
>>>>>>> dd27845dca3334feaafe4dfa6bae253b80dccb7f
