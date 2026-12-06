# Milify: Guided Milestones for Every Tech Project

A Django web application for organizing technology projects into structured phases, milestones, and tasks with role-based collaboration and progress tracking.

## Deployment Link

- **Live App:** https://milify-app.onrender.com
- **Repository:** https://github.com/ZyrilR/Milify-Restauro-ZyrilRyle-G01

## Test Accounts (Test Passwords Only)

| Role | Username | Email | Password |
| --- | --- | --- | --- |
| Owner | `ownertest` | `ownertest@gmail.com` | `Password@123` |
| Member | `membertest` | `membertest@gmail.com` | `Password@321` |

## Deployment Steps Followed (Render + Supabase)

1. **Prepared Django for production:** Added `gunicorn`, `whitenoise`, and `dj-database-url` to [requirements.txt](requirements.txt); updated [milify/settings.py](milify/settings.py) for `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `WhiteNoise` compressed static serving, HTTPS headers, `DEBUG=False`, and PostgreSQL configuration; and added [build.sh](build.sh), [.python-version](.python-version), and [render.yaml](render.yaml).
2. **Configured Supabase PostgreSQL:** Created a Supabase project and obtained the Session Pooler connection credentials (`POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`).
3. **Created the Render Web Service:** Connected the GitHub repository (`main` branch, Python runtime, Free tier) with Build Command `bash build.sh` and Start Command `gunicorn milify.wsgi:application --bind 0.0.0.0:$PORT`.
4. **Set production environment variables on Render:** Added `PYTHON_VERSION` (`3.12.10`), `DEBUG` (`False`), `SECRET_KEY`, `ALLOWED_HOSTS` (`milify-app.onrender.com`), `CSRF_TRUSTED_ORIGINS` (`https://milify-app.onrender.com`), and the Supabase `POSTGRES_*` credentials.
5. **Deployed and migrated:** Triggered deployment on Render so [build.sh](build.sh) installed dependencies, ran `python manage.py collectstatic --no-input`, and applied migrations via `python manage.py migrate --no-input` against Supabase.

## Local Setup & Tests

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
# Copy .env.example to .env and fill in values
python manage.py migrate
python manage.py runserver
```

Run the automated test suite (uses an isolated local SQLite database):

```powershell
python manage.py test
```
