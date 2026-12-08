# RiderGuard

RiderGuard is a fare-transparency system for Filipino ride-hailing and delivery riders (Maxim, MoveIt, Grab
and others). Riders log each trip's fare breakdown and the system checks it against reference commission rates,
flagging overcharged commission and short payouts. (A Dispute Vault for evidence is planned as future work.)

**IT317 / CSIT327 – G2 · Proponent: Kazt Andre S. Ovalo**

## Live deployment

**Deployment link:** https://riderguard-ovalo.onrender.com

Hosted on Render (free web service, Singapore) with a Supabase PostgreSQL database (session pooler,
Southeast Asia / Singapore). Deployed from the `main` branch. The free instance sleeps when unused, so the first
page load after a while can take up to a minute.

### Test accounts (test passwords only)

| Role | Username | Password |
|---|---|---|
| Admin | `demo_admin` | `AdminDemo#2026` |
| Rider | `demo_rider` | `RiderDemo#2026` |

`demo_rider` has sample trips (two of them flagged by the Fare Checker) and `demo_admin` can manage users,
reference rates and view all trips. Both accounts and the sample data are recreated by `seed_demo` on each deploy.

## Core feature (Project Development 2): Trip Logger & Fare Checker

Riders log each trip's fare breakdown (gross fare, commission, other deductions, tips, net received, optional
receipt photo). On every save, the **Fare Checker** compares the trip against the admin-managed **reference
commission rate** that was in effect on the trip date and flags the trip when:

1. the commission deducted is higher than the reference rate allows, or
2. the net amount received is lower than *gross − deductions + tips*.

Differences within ₱1.00 or 1% of the gross fare (whichever is larger) are treated as rounding and not flagged.

| Role | What they can do |
|---|---|
| **Rider** | Log, list/filter, view, edit and delete **their own** trips; see the fare check result per trip; see weekly earnings, flagged fares and possible underpayment on the rider dashboard |
| **Admin** | Add, edit and delete reference commission rates (saving re-checks affected trips); view **all** riders' trips and flags read-only; see trip and flag statistics on the admin dashboard |

| Layer | Where |
|---|---|
| Models | `trips/models.py`: `Platform`, `CommissionRate` (FK → Platform, User), `Trip` (FK → User, Platform, CommissionRate) |
| Fare check logic | `trips/fare_check.py` |
| Rider views / URLs / forms | `trips/views.py`, `trips/urls.py` (`/trips/`), `trips/forms.py` |
| Admin views / URLs | `adminpanel/fare_views.py`, `adminpanel/urls.py` (`/panel/rates/`, `/panel/trips/`) |
| Templates | `trips/templates/trips/`, `adminpanel/templates/adminpanel/rate_*.html`, `trip_*.html` |
| Tests | `trips/tests.py` |

## Project Development 1: Account Feature

| Requirement | Where |
|---|---|
| Registration with validation (required fields, email format, unique username/email, password confirmation) | `accounts/forms.py` → `RegistrationForm`, `/accounts/register/` |
| Hashed passwords via Django auth | `UserCreationForm` / `set_password` (PBKDF2) |
| Login (username **or** email) with error message, logout that ends the session | `/accounts/login/`, `/accounts/logout/` (POST) |
| Protected pages redirect to login | `@login_required`, `LOGIN_URL = "accounts:login"` |
| Two roles: **Rider** and **Admin** | `accounts.models.User.role` |
| Role-based dashboards, role-specific navigation | `/dashboard/` → `/dashboard/rider/` or `/panel/` |
| Blocking another role's dashboard by URL | `accounts/decorators.py` → `rider_required`, `admin_required` |
| View and edit own profile (name, email, contact number, photo, vehicle, platforms) | `/accounts/profile/`, `/accounts/profile/edit/` |
| User illustration | `static/img/` (default avatar, rider and admin illustrations) |
| Custom admin panel (Django admin is **not** installed) | `adminpanel` app, `/panel/users/` |

## Tech stack

- Django 5.2 (backend + Django templates)
- PostgreSQL (local PostgreSQL or Supabase); SQLite is not used
- python-dotenv for secrets, Pillow for profile photos and receipt images

## Setup

```bash
git clone https://github.com/KaztAndreOvalo/RiderGuard-Ovalo-KaztAndre-G2.git
cd RiderGuard-Ovalo-KaztAndre-G2
python -m venv venv
venv\Scripts\activate          # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
copy .env.example .env         # macOS/Linux: cp .env.example .env
```

Edit `.env` and set `SECRET_KEY` and your PostgreSQL credentials (or a `DATABASE_URL`). For Supabase, use the
connection details from **Project Settings → Database** and set `DB_SSLMODE=require`.

Create the database (local PostgreSQL), then migrate, load demo data and run:

```bash
psql -U postgres -c "CREATE DATABASE riderguard_db;"
python manage.py migrate           # also seeds the platforms (Maxim, MoveIt, Grab, ...)
python manage.py seed_demo         # test accounts + sample reference rates + sample trips
python manage.py runserver
```

Open http://127.0.0.1:8000/ and log in with a test account:

| Role | Username | Password |
|---|---|---|
| Admin | `demo_admin` | `AdminDemo#2026` |
| Rider | `demo_rider` | `RiderDemo#2026` |

These are test passwords for local grading only. You can also create your own admin with
`python manage.py createsuperuser`; superusers always get the Admin role.

> The sample reference rates created by `seed_demo` are for testing. Admins should replace them with the
> platforms' published commission rates under **Rates** in the admin panel.

## Deployment steps (Render + Supabase)

These are the steps followed to deploy the live site.

1. **Production settings in the code** (branch `deploy/production-settings`):
   - `settings.py` reads everything from environment variables with `django-environ`; `DEBUG` defaults to `False`
     and the app refuses to start with the insecure dev `SECRET_KEY` when `DEBUG` is off.
   - `ALLOWED_HOSTS` / `CSRF_TRUSTED_ORIGINS` automatically include Render's `RENDER_EXTERNAL_HOSTNAME`.
   - `DATABASE_URL` is used when set (Supabase); HTTPS, secure cookies and HSTS are on when `DEBUG=False`.
   - Static files are served by WhiteNoise (`CompressedManifestStaticFilesStorage`); the app runs on `gunicorn`.
   - `build.sh` runs `pip install`, `collectstatic`, `migrate` and (with `SEED_DEMO=true`) `seed_demo`.
   - `render.yaml` (Render Blueprint) describes the web service; secrets are not stored in it.
2. **Database (Supabase):** created a project in *Southeast Asia (Singapore)* with a letters-and-digits database
   password and the Data API turned off, then copied the **Session pooler** connection string
   (`postgresql://postgres.<project-ref>:<password>@aws-1-ap-southeast-1.pooler.supabase.com:5432/postgres?sslmode=require`).
3. **Hosting (Render):** New → Blueprint → this public repository, branch `main`. Render read `render.yaml`,
   generated `SECRET_KEY` and `RECEIPT_ENCRYPTION_KEY`, and asked for `DATABASE_URL`, which was pasted into the
   dashboard (it is never committed). Deploy Blueprint ran `./build.sh` and started
   `gunicorn riderguard.wsgi:application`.
4. **Checks on the live site:** HTTPS (HTTP redirects to HTTPS), CSS loads, login for both roles, logging/flagging/
   deleting a trip with an encrypted receipt, admin rates and all-trips pages, and the custom 404 page for
   invalid URLs (no Django debug page).

Environment variables on Render:

| Key | Value |
|---|---|
| `DEBUG` | `False` |
| `SECRET_KEY` | generated by Render |
| `RECEIPT_ENCRYPTION_KEY` | generated by Render |
| `DATABASE_URL` | Supabase session pooler URL (set in the dashboard) |
| `SEED_DEMO` | `true` |
| `SECURE_HSTS_SECONDS` | `3600` |
| `WEB_CONCURRENCY` | `2` |

## Run the tests

The tests need the same PostgreSQL connection as the app (Django creates and drops a temporary
`test_<DB_NAME>` database, so the database user needs the `CREATEDB` permission).

```bash
venv\Scripts\activate          # macOS/Linux: source venv/bin/activate
python manage.py test          # all 83 tests
python manage.py test trips    # core feature only (Trip Logger, Fare Checker, PD3 hardening)
python manage.py test trips.test_hardening -v 2   # PD3 hardening tests, one line per test
```

Expected result: `Ran 83 tests ... OK`.

| Test file | What it covers |
|---|---|
| `accounts/tests.py` | Registration validation, hashed passwords, login/logout, role redirects, profile ownership |
| `adminpanel/tests.py` | Custom admin panel user management |
| `trips/tests.py` | Trip CRUD, ownership, validation, Fare Checker rules, admin rates, `seed_demo` |
| `trips/test_hardening.py` | PD3: encrypted receipts and who can see them, POST-only deletes, CSRF, custom 404/500, invalid IDs, XSS escaping, query counts, database constraints, rate sourcing rules |

## Hardening (Project Development 3)

- **Config:** `django-environ` reads real environment variables, then `.env`, then safe defaults.
  `DEBUG` is cast to a real boolean, and the app refuses to start with the insecure dev `SECRET_KEY` when `DEBUG=False`.
  Optional `DATABASE_URL` (Supabase session pooler); PostgreSQL only.
- **Errors:** custom 400, 403, 404, 500 and CSRF pages; no debug pages when `DEBUG=False`.
- **Access control:** every core view requires login and checks the role in the view; another user's trip
  or receipt returns 404; deletes ask for confirmation and only delete on POST; CSRF on every form.
- **Data integrity:** database `CheckConstraint`s (positive fare, no negative amounts, commission not above
  the fare, rate 0–100%, valid roles), `PROTECT` / `CASCADE` / `SET_NULL` chosen per relation,
  `transaction.atomic()` on every write, redirect after POST and a double-submit guard.
- **Receipts:** encrypted with Fernet (`RECEIPT_ENCRYPTION_KEY`) in `private_media/`, served only through an access-checked view.
- **Deploy-ready:** WhiteNoise for static files, HTTPS settings behind a proxy, `build.sh` and `gunicorn`.
  With `DEBUG=False` locally, run `python manage.py collectstatic` first.

## Project structure

```
accounts/     custom User model, registration, login/logout, profile, role decorators
dashboard/    rider dashboard + role-based redirect after login
adminpanel/   custom admin panel: dashboard, user management, reference rates, all trips (read-only)
trips/        core feature: Trip Logger + Fare Checker (models, forms, views, fare_check.py, seed_demo)
templates/    base layout, home page, shared partials
static/       CSS and SVG illustrations
docs/         Project Development reports and the Final SDD (PDF)
build.sh      Render build script (install, collectstatic, migrate, seed_demo)
render.yaml   Render Blueprint (web service definition, no secrets)
riderguard/   project settings and URLs
```

## Git workflow

- `main`: stable releases only, updated through a Pull Request from `develop`.
- `develop`: integration branch, created from `main`.
- Work branches from `develop`, merged back through a Pull Request: `feature/<name>`, `fix/<issue>`, `hardening/<area>`, `test/<area>`.

Project Development 4 branches: `deploy/production-settings`, `deploy/readme-deployment`, `docs/final-sdd`.
Project Development 3 branches: `fix/pd2-outstanding-issues`, `hardening/security-and-errors`, `hardening/data-integrity`,
`test/core-feature-tests`, `docs/pd3-report`.
Project Development 2 branches: `feature/trip-logger`, `feature/fare-checker`, `feature/pd2-docs`.
Project Development 1 branches: `feature/custom-user-model`, `feature/registration`, `feature/login-logout`,
`feature/role-dashboards`, `feature/custom-admin-panel`, `feature/user-profile`, `feature/tests-and-docs`,
`fix/login-error-message`, `feature/crimson-theme`. Merged branches are kept, not deleted.
