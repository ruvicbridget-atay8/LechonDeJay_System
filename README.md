# Lechon De Jay System

A full-stack point-of-sale and inventory system for Lechon De Jay. It provides
authentication, transactions, stock management, shifts, discounts, reports,
accounts, and approval workflows.

## Technology

- Frontend: HTML, CSS, and JavaScript
- Backend: Python 3.12 and Flask
- Database: MySQL 8.0 (Railway in production)
- Image storage: Cloudinary
- Containerization: Docker
- Deployment: Vercel

## Features

- POS transactions and payment processing
- Inventory, stock movements, and product images
- Shift opening and closing
- Discounts and transaction refunds or voiding
- Sales and inventory reports
- User accounts, roles, and approval requests
- Session-based authentication

## Project Structure

backend/
  app/
    models/
    routes/
    services/
  config.py
  requirements.txt
  run.py
frontend/
  assets/
  scripts/
  styles/
database/
  migrations/
  schema.sql
  seed_data.sql
docker-compose.yml


## Requirements

- Docker Desktop with Docker Compose
- Alternatively:
  - Python 3.12
  - MySQL 8.0

## Docker Setup

Create a `.env` file in the repository root. Do not commit this file.

```dotenv
LOCAL_DB_USER=lechon_app
LOCAL_DB_PASSWORD=replace-with-a-local-database-password
MYSQL_ROOT_PASSWORD=replace-with-a-root-password
SECRET_KEY=replace-with-a-long-random-secret
CLOUDINARY_CLOUD_NAME=your-cloud-name
CLOUDINARY_API_KEY=your-api-key
CLOUDINARY_API_SECRET=your-api-secret
```

Docker Compose creates and uses the local MySQL database named `railway`, which
matches the mounted schema, trigger, and seed SQL files. It uses the local
MySQL container by default. To point the backend at Railway instead, add the
Railway connection values to the same `.env` file:

```dotenv
DB_HOST=your-railway-public-host
DB_PORT=your-railway-public-port
DB_USER=your-railway-user
DB_PASSWORD=your-railway-password
DB_NAME=your-railway-database
```

Use Railway's public TCP host and port. The local MySQL container still starts,
but the backend uses the `DB_*` values and sends application queries to Railway.
Local app activity can therefore change live Railway data.

Start the application:

```powershell
docker compose up --build
```

Services:

- Frontend: http://127.0.0.1:8080
- Backend: http://127.0.0.1:5000
- Health check: http://127.0.0.1:5000/health
- Database connectivity: http://127.0.0.1:5000/database-test

Stop the services:

```powershell
docker compose down
```

To remove the MySQL data volume as well:

```powershell
docker compose down -v
```

## Vercel Deployment

Deploy this repository as one Vercel project with the repository root as the
project root. The `frontend` service serves the static site. The `backend`
service runs Flask, and `vercel.json` routes API paths to it on the same
public origin.

Add these environment variables to the Vercel project:

```text
FLASK_ENV=production
DB_HOST=<Railway public MySQL host>
DB_PORT=<Railway public MySQL port>
DB_USER=<Railway MySQL user>
DB_PASSWORD=<Railway MySQL password>
DB_NAME=<Railway database name>
SECRET_KEY=<long random secret>
CLOUDINARY_CLOUD_NAME=<Cloudinary cloud name>
CLOUDINARY_API_KEY=<Cloudinary API key>
CLOUDINARY_API_SECRET=<Cloudinary API secret>
```

Use the Railway database's public TCP host and port so Vercel can connect; a
Railway private hostname is not reachable from Vercel. The frontend and API
share the Vercel origin, while MySQL remains on Railway.

## Local Python and MySQL Setup

1. Create a MySQL database named `lechondejay_db`.
2. Run the SQL files in `database/` in numeric order, starting with the schema
   and migrations, followed by triggers and seed data.
3. Create `backend/.env`:

```dotenv
FLASK_ENV=development
DB_HOST=localhost
DB_PORT=3306
DB_USER=your-mysql-user
DB_PASSWORD=your-mysql-password
DB_NAME=lechondejay_db
SECRET_KEY=replace-with-a-long-random-secret
CLOUDINARY_CLOUD_NAME=your-cloud-name
CLOUDINARY_API_KEY=your-api-key
CLOUDINARY_API_SECRET=your-api-secret
```

4. Install and run the backend:

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
```

5. Serve `frontend/` with VS Code Live Server or another static HTTP server.
   When served from localhost, the frontend automatically uses
   `http://127.0.0.1:5000` for API requests.

The backend requires `SECRET_KEY` and MySQL connection settings. Image uploads
require valid Cloudinary credentials.

## Test Accounts

| Role    | Username   | Password       |
|---------|------------|----------------|
| Admin   | `admin`    | `Admin@123`    |
| Cashier | `cashier1` | `Cashier@123`  |

## Tests

Run the backend test suite from the repository root:

```powershell
python -m pytest backend/tests
```

## API Overview

The Flask API includes routes for:

- `/auth`
- `/inventory`
- `/stock`
- `/users`
- `/shifts`
- `/reports`
- `/discounts`
- `/transactions`
- `/approvals`

All mutating API requests use JSON or multipart form data where applicable.
Session cookies are used for authentication.

## Security

- Keep database passwords, Flask secrets, and Cloudinary credentials private.
- Do not commit `.env` files.
- Replace the development credentials before deploying.
- If credentials have already been exposed in source control or shared files,
  rotate them in MySQL and Cloudinary immediately.
