# Free deployment: Render + Neon + Upstash + Vercel

Everything below uses free plans. Free tiers change - check each provider's pricing page when you sign up.

| Part | Service | Notes |
|---|---|---|
| Gateway (FastAPI) | Render web service (Docker) | Sleeps after ~15 min idle; first request then takes a while |
| Fake provider (SIMULATED) | Render web service (Docker) | For outage/fallback demos |
| PostgreSQL | Neon | Free plan, no credit card |
| Redis | Upstash | Free plan; uses `rediss://` (TLS) |
| Admin dashboard (Next.js) | Vercel | Hobby plan |
| Grafana / Prometheus / Jaeger | Your laptop | Too heavy for free hosting - use screenshots/recordings |

## 1. Push to GitHub
Make sure `git status` shows no `.env` file, then `git push`.

## 2. Create the databases
1. **Neon** -> create a project -> copy the connection string (`postgresql://...neon.tech/neondb?sslmode=require...`).
   Use the **direct** (non-pooled) connection string. You can paste it as-is: the gateway converts it to the asyncpg format.
2. **Upstash** -> create a Redis database -> copy the `rediss://default:...@...upstash.io:6379` URL.

## 3. Generate the encryption key (on your laptop)
```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
Keep it somewhere safe (password manager). It encrypts provider API keys in the database.

## 4. Deploy to Render
1. Render -> **New -> Blueprint** -> choose your GitHub repo. Render reads `render.yaml` and creates both services.
2. When asked, fill in `DATABASE_URL`, `REDIS_URL`, `MASTER_ENCRYPTION_KEY`.
3. After the fake provider is live, copy its URL into the gateway's `FAKE_PROVIDER_URL` and redeploy the gateway.
4. The gateway runs `alembic upgrade head` and `sync_config` automatically on every start.
5. Check `https://<gateway>.onrender.com/healthz` -> `{"status":"ok"}` and `/readyz` -> `ready`.

## 5. Create your first team, key and admin (from your laptop, pointing at Neon)
```powershell
cd backend
$env:DATABASE_URL="<your Neon connection string>"
$env:REDIS_URL="<your Upstash URL>"
$env:MASTER_ENCRYPTION_KEY="<same key as on Render>"
python -m scripts.seed                      # prints a ModelFlow API key once
$env:ADMIN_PASSWORD="<a long password>"
python -m scripts.create_admin you@example.com
```
Close the terminal afterwards so these values don't stay in memory.

## 6. Deploy the dashboard to Vercel
1. Vercel -> **Add New -> Project** -> import the repo -> **Root Directory: `frontend`**.
2. Environment variable: `MODELFLOW_API_URL = https://<gateway>.onrender.com`
3. Deploy, open the URL, log in with the admin you created.

## 7. Demo
- Call the gateway with any OpenAI SDK by setting `base_url` to `https://<gateway>.onrender.com/v1` and the API key.
- Outage demo: `POST https://<fake-provider>.onrender.com/control/fake-model-a` with `{"mode": "error500"}`,
  then send requests -> they are served by `fake-secondary`, and the dashboard shows the open circuit.
  Results from the fake provider are **SIMULATED** - say so when you present them.

## Security checklist
- [ ] No `.env` in git (`git log --all -- .env` shows nothing)
- [ ] `MASTER_ENCRYPTION_KEY` only in Render + your password manager
- [ ] `METRICS_TOKEN` set (Render generates it) so `/metrics` isn't public
- [ ] Real provider keys entered only through the dashboard's Providers page (stored encrypted)
