# Deploying Chateau Social to AWS

One EC2 instance runs the app (API + built frontend) and Postgres with Docker Compose. The Gemini
key lives in AWS Secrets Manager and is read by the app through the instance's IAM role; logs go to
CloudWatch. There is no SSH: you connect through AWS Systems Manager (Session Manager).

```mermaid
flowchart LR
    U["You (browser)<br/>only your IP allowed"] -->|HTTP :80| SG["Security group"]
    SG --> EC2
    subgraph EC2["EC2 t3.small, Amazon Linux 2023"]
        APP["app container<br/>FastAPI + React build"] --> DB[("db container<br/>Postgres + pgvector")]
    end
    APP -->|IAM role| SM["Secrets Manager<br/>chateau/gemini"]
    APP -->|HTTPS| GEM["Gemini API"]
    EC2 -->|awslogs| CW["CloudWatch Logs<br/>/chateau-social"]
    SSM["Session Manager"] -.-> EC2
```

Region used everywhere: **Europe (Frankfurt) `eu-central-1`**. If you pick another region, change it in
`infra/ec2-user-data.sh` and `infra/iam-policy.json` too.

---

## Part A — test the production image on your computer (5 minutes, free)

This builds exactly what AWS will run, so build errors show up here and not on the server.

1. Start Docker Desktop and the local database: `docker compose up -d db`
2. From the project root, build the image (first time 3-5 minutes):
   ```
   docker build -t chateau-social .
   ```
3. Run it against your local database:
   ```
   docker run --rm -p 8080:8000 --env-file .env -e DATABASE_URL=postgresql://chateau:chateau@host.docker.internal:5432/chateau chateau-social
   ```
4. Open http://localhost:8080 — the app and the API are now served by one container.
   Stop it with Ctrl+C.

---

## Part B — set up AWS

### 1. Budget alert (do this first)
Billing and Cost Management → **Budgets** → Create budget → *Use a template* → **Monthly cost budget**
→ amount **$10** → your email → Create. You get an email if spending heads past $10.

### 2. Store the Gemini key in Secrets Manager
Secrets Manager → **Store a new secret** →
- Secret type: **Other type of secret**
- Key/value: key `GEMINI_API_KEY`, value: your key
- Secret name: **`chateau/gemini`** (exactly this)
- Leave rotation off → Store.

**If your user is not allowed to create secrets** ("not authorized to perform: secretsmanager:CreateSecret",
common on course or company accounts): skip this step. After the server is running you save the key on
the server instead (step 6). It is stored in `/opt/chateau-social/.env`, readable by root only, never in Git.

### 3. IAM role for the server
IAM → **Roles** → Create role →
- Trusted entity: **AWS service**, use case **EC2** → Next
- Add permission: **AmazonSSMManagedInstanceCore** (lets you connect without SSH) → Next
- Role name: **`chateau-social-ec2`** → Create role.

Open the new role → *Add permissions* → **Create inline policy** → **JSON** → paste the contents of
[`infra/iam-policy.json`](../infra/iam-policy.json) → Next → name `chateau-social-app` → Create.
This allows exactly two things: reading the `chateau/gemini` secret and writing logs to `/chateau-social`.

### 4. Launch the server
EC2 → **Launch instance**:

| Setting | Value |
|---|---|
| Name | `chateau-social` |
| AMI | **Amazon Linux 2023** (64-bit x86) |
| Instance type | **t3.small** (2 GB RAM; Free Tier eligible for accounts created after July 2025) |
| Key pair | **Proceed without a key pair** |
| Network settings → Edit | Create security group `chateau-social-web`. Remove the SSH rule. Add rule: **HTTP**, port 80, source **My IP** |
| Storage | **20 GiB gp3** |
| Advanced → IAM instance profile | `chateau-social-ec2` |
| Advanced → Metadata response hop limit | **2** (lets the app container use the IAM role) |
| Advanced → User data | paste the whole file [`infra/ec2-user-data.sh`](../infra/ec2-user-data.sh) |

The repository must be **public** for the server to download it (or change `REPO_URL` in the script).
Click **Launch instance**.

### 5. Open the app
The first start installs Docker and builds the image: about **8-12 minutes**.
EC2 → Instances → select `chateau-social` → copy **Public IPv4 address** → open `http://<that IP>`
(http, not https). Check `http://<IP>/api/health`: `"status": "ok"`, `"api_key_set": true`.

The database starts empty: upload 10+ photos on the start page to make the first plan.

### 6. Only if you skipped Secrets Manager: save the key on the server
EC2 → select the instance → **Connect** → **Session Manager** → Connect, then run:
```
sudo bash /opt/chateau-social/infra/set-key.sh
```
Paste the key when asked (it is not shown while typing) and press Enter. After about 30 seconds
`http://<IP>/api/health` shows `"api_key_set": true`.

---

## Watching and maintaining it

- **Logs:** CloudWatch → Log groups → `/chateau-social` → streams `app` and `db`.
- **Connect to the server:** EC2 → select the instance → **Connect** → *Session Manager* → Connect. Useful commands:
  ```
  sudo tail -n 50 /var/log/cloud-init-output.log                      # first-start progress
  cd /opt/chateau-social && sudo docker compose -f docker-compose.prod.yml ps
  ```
- **Deploy new code:** push to GitHub from your computer, then on the server:
  ```
  sudo bash /opt/chateau-social/infra/update.sh
  ```
- **Your IP changed** (site stops loading at home/office): EC2 → Security groups →
  `chateau-social-web` → Edit inbound rules → HTTP source → *My IP* → Save.
- **Pause to save money:** Instance state → **Stop** (no compute or IP charge while stopped; data is
  kept; the public IP changes when you start it again). Docker restarts the app automatically.

## Security choices

- The app has no login, so HTTP is open **only to your IP** (security group).
- No SSH port; access through Session Manager with IAM.
- The Gemini key is only in Secrets Manager; the role can read only that one secret.
- Postgres is not published to the internet; its password is random (in `/opt/chateau-social/.env`, mode 600).
- Containers run as a non-root user; logs leave the server for CloudWatch.
- Limitation: plain HTTP. For a public deployment add HTTPS (e.g. a domain + CloudFront or a load
  balancer with an ACM certificate) and a login.

## Cost estimate (Frankfurt, on-demand)

| Item | Price | Per month (always on) |
|---|---|---|
| EC2 t3.small | about $0.024 / hour | about $17.50 |
| Public IPv4 address | $0.005 / hour | about $3.65 |
| EBS 20 GiB gp3 | about $0.10 / GiB-month | about $2 |
| Secrets Manager | $0.40 / secret | $0.40 |
| CloudWatch Logs | a few MB | under $0.10 |
| **Total** | | **about $24 / month, about $0.80 / day** |

New AWS accounts (after 15 July 2025) get $100 in credits (up to $200), which covers this for months;
stopping the instance between demos cuts the cost to about $2.50/month (storage + secret).
Gemini calls are on the free tier.

## Teardown (when the project is graded)

1. EC2 → Instances → `chateau-social` → **Terminate** (also deletes its disk).
2. EC2 → Security groups → delete `chateau-social-web`.
3. Secrets Manager → `chateau/gemini` → Actions → **Delete secret** (minimum 7-day waiting period).
4. CloudWatch → Log groups → delete `/chateau-social`.
5. IAM → Roles → delete `chateau-social-ec2`.
6. Optional: delete the budget.

## Troubleshooting

| Symptom | Check |
|---|---|
| Page does not load after 15 minutes (timeout) | Security group allows HTTP from your current **IPv4** address. "My IP" can fill in an IPv6 address (e.g. `2a02:...`); the site is reached over IPv4, so set the source to `<your IPv4>/32`. Then `cloud-init-output.log` for errors |
| Session Manager: "not authorized to perform: ssm:StartSession" | Restricted account. Launch with a key pair, add an SSH rule for your IPv4 address, connect with `ssh -i chateau-social-key.pem ec2-user@<IP>` (on Windows first restrict the key file: `icacls key.pem /inheritance:r` and `icacls key.pem /grant:r "$($env:USERNAME):(R)"`), run the commands there, then remove the SSH rule |
| `api_key_set: false` in /api/health | Secret name is exactly `chateau/gemini` in eu-central-1; inline policy attached; hop limit 2; then `sudo docker compose -f docker-compose.prod.yml restart app` |
| Build stops with "killed" | Instance type is t3.small (not micro); swap was created (`free -h`) |
| No logs in CloudWatch | Inline policy includes the `logs:*` actions; region matches |

## Deployment log (first deployment, 18 Dec 2026)

- Account restrictions: `secretsmanager:CreateSecret` and `ssm:StartSession` not allowed for the IAM user;
  IAM role creation allowed. Used the fallback: Gemini key saved on the server with `infra/set-key.sh`,
  access over SSH (key pair, port 22 from one IPv4 address, removed afterwards).
- Bug found: the first user-data script stopped at the Buildx version lookup (`curl | grep -m1` gave curl
  exit 23 under `set -o pipefail`). Fixed by downloading the JSON to a file first; remaining steps run by hand.
- The launch wizard's "My IP" created an IPv6 HTTP rule; the site timed out over IPv4 until the rule was
  changed to the IPv4 address.
- Result: image built on the instance in 44 s; `app` and `db` containers healthy; logs in CloudWatch
  `/chateau-social`; app reachable at `http://<public IP>`.
