# SkillSync

Peer skill matching for students. Flask app with a MySQL-compatible database.

**Live site:** [Open SkillSync](https://skillsync-yu30.onrender.com)

> **Note:** The site may take up to a minute to load if it hasn't been used recently. Please wait while it starts up.

> [!IMPORTANT]
> SkillSync was made for students of Shiv Nadar University only, so you need an `@snu.edu.in` email to register. Minor changes to the code are needed to open it to others.

## Put it online for free

You need three free accounts: GitHub (code), TiDB Cloud (database) and Render (website).

### 1. Database: TiDB Cloud
1. Sign up at https://tidbcloud.com and create a **Starter** instance. Pick the AWS Singapore region if it is offered, so it sits near the Render region below.
2. Open the instance, click **Connect**, and generate a password.
3. Keep the **host**, **username** (including the prefix before the dot) and **password** ready. You don't need to run any SQL: the app creates its tables.

### 2. Code: GitHub
1. Create a new repository and upload everything in this folder, with `app.py` at the top level.
2. Check that `templates` and `static` arrived as folders.

### 3. Website: Render
1. Sign up at https://render.com with GitHub.
2. Choose **New > Blueprint** and pick your repository. Render reads `render.yaml`.
3. Enter `DB_HOST`, `DB_USER` and `DB_PASSWORD` from step 1, then deploy.
4. Open the `onrender.com` address Render shows you and create the first account.

If you prefer **New > Web Service**, use these settings:

| Setting | Value |
|---|---|
| Build command | `pip install -r requirements.txt` |
| Start command | `gunicorn app:app --workers 1 --threads 4` |
| Instance type | Free |
| Environment variables | `DB_HOST`, `DB_USER`, `DB_PASSWORD`, `DB_PORT=4000`, `DB_NAME=skillsync`, `DB_SSL=true`, `SECRET_KEY` (a long random value) |

If the site says it can't reach its database, open **Logs** in Render. Recheck the three database values, then the instance's network access settings in TiDB Cloud.

## Turn on Google login (optional)

Do this after the site is live, because Google needs its address.

1. Go to https://console.cloud.google.com and create a project.
2. Open **Google Auth Platform** and set up the app name and support email. For the audience, choose **Internal** if it is offered (university accounts only), otherwise **External**.
3. Go to **Clients > Create client** and choose **Web application**.
4. Under **Authorized redirect URIs**, add your site's address followed by `/auth/google/callback`, for example `https://skillsync.onrender.com/auth/google/callback`. For testing on your computer, also add `http://127.0.0.1:5000/auth/google/callback`.
5. Copy the **client ID** and **client secret**.
6. In Render, open the service, go to **Environment**, add `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`, and save so it redeploys.

The **Continue with Google** button appears once both values are set. Only university Google accounts are accepted. If Google shows `redirect_uri_mismatch`, the address in step 4 isn't exactly the same as your site's.

## Run it on your computer

With MySQL running, set your password and start the app:

```bash
pip install -r requirements.txt
export DB_PASSWORD=your_mysql_password     # Windows PowerShell: $env:DB_PASSWORD="your_mysql_password"
python app.py
```

Open http://127.0.0.1:5000. This uses a database called `skillsync`. Accounts from the original version can't log in, because passwords are now stored differently. To keep the old data untouched, also set `DB_NAME=skillsync_web`.

## Team

- Pranshu Upadhyay
- Prachee Mahapatra
- Prateek Gupta
- Viraja Palleti
- Sanya Tripathi

Submitted to Prof. Sonia Khetarpaul for CSD 317, Introduction to Database Systems.
