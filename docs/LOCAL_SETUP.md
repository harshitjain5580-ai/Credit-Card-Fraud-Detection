# Run the project locally

Open the repository folder in VS Code. Use PowerShell terminals starting in that folder. The saved models and sample transactions are included, so you can try the dashboard before downloading the full training dataset.

Choose one way to run the backend below, then start the React client. Both paths use Node.js 22.12 or newer in the 22.x series for the client.

## Option A — Docker Compose

Install Docker with Compose. It runs PostgreSQL 17, the model service and the API. The API applies the database migrations at startup.

1. Create a local `.env` file beside [docker-compose.yml](../docker-compose.yml). Set `POSTGRES_PASSWORD`, `JWT_SECRET` and `ML_API_KEY` to **three different random values**. Use URL-safe characters for the database password and at least 32 characters for the JWT secret. To generate a suitable value, run the following command once per setting and save each value privately.

   ```powershell
   node -e "console.log(require('node:crypto').randomBytes(32).toString('hex'))"
   ```

2. From the repository root, run:

   ```powershell
   docker compose up --build -d
   docker compose ps
   ```

3. Wait for the services to show as healthy. The API is available at `http://localhost:5000`; the model service and database are on the Compose network. To see why startup is taking time, use `docker compose logs ml api`. Continue to **Start the client** below.

Use `docker compose stop` to stop the containers. The named PostgreSQL volume keeps your accounts and transactions between runs.

## Option B — Python and PostgreSQL on Windows

Install Python 3.12 and start PostgreSQL. Create an empty database such as `fraud_dashboard` with pgAdmin or your usual PostgreSQL tool.

### 1. Configure the API

On first setup, copy the API settings in the repository root:

```powershell
if (!(Test-Path server/.env)) { Copy-Item server/.env.example server/.env }
```

Open `server/.env` and set the values below. You can use the random-value command above to generate the two different secrets.

| Setting | Local value |
| --- | --- |
| `DATABASE_URL` | Your database URL, for example `postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/fraud_dashboard`. Replace the username, password and database name as needed. |
| `JWT_SECRET` | A random string of at least 32 characters. |
| `CLIENT_URL` | `http://localhost:5173` |
| `ML_SERVICE_URL` | `http://localhost:8000` |
| `ML_API_KEY` | A second random secret. Use the same value in the model terminal. |

### 2. Start the model service

In the first terminal, run:

```powershell
cd ml-service
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip==26.2
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:ML_API_KEY = Read-Host 'Enter the ML_API_KEY from server/.env'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Leave this terminal running. The service reads the key from its process environment. Its [health endpoint](http://localhost:8000/health) returns `model_loaded` when the saved model is ready.

### 3. Start the API

In a second terminal, run:

```powershell
cd server
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip==26.2
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/migrate_database.py
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 5000
```

The migration and the API both read `server/.env`. Leave this terminal running. On subsequent runs, reuse the virtual environments. Apply migrations after pulling changes to the database schema.

## Start the client

In a fresh terminal at the repository root, run:

```powershell
cd client
if (!(Test-Path .env)) { Copy-Item .env.example .env }
npm ci
npm run dev
```

Set `VITE_API_URL=http://localhost:5000` and `VITE_USE_MOCK=false` in `client/.env`, as shown in the [client example](../client/.env.example). Restart Vite after changing these values. Open the [local website](http://localhost:5173) and register. Save the one-time recovery codes. A new account starts empty. Use **Simulate** to score historical samples and add them to the dashboard.

## Check storage and scoring

- Open the [API health endpoint](http://localhost:5000/health). A working database returns `{"status":"ok","database":true}`.
- Under **Batch AI analysis**, choose **Combined: XGBoost + Random Forest** and analyse a compatible CSV to check both trained models. If scoring fails on the native setup, check the model health endpoint and confirm both processes use the same `ML_API_KEY`.

## Optional modes

- **Frontend only** — `VITE_USE_MOCK=true` uses the browser's mock adapter with sample responses. Set it back to `false` and restart Vite to reconnect to the Python API.
- **Test checkout** — `MOCK_CHECKOUT_ENABLED=true` on the API enables the provider-free checkout with the real database. Leave `PAYMENTS_ENABLED=false` and `ALLOW_LIVE_PAYMENTS=false` for this mode. In the native setup edit `server/.env` and restart the API. For Compose, set the flag in the API service's environment and recreate the service. See the [payment guide](PAYMENT_HANDOFF.md).
