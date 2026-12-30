# QUIZ BDG PLAY STAR ROBOT

[![Deploy](https://www.herokucdn.com/deploy/button.svg)](https://heroku.com/deploy)
Telegram quiz bot: button menu, AI quizzes, results with rank, stars and referrals,
daily streak, admin panel with sub-admins, and an e-book shop with manual UPI payment.

## Run on Termux (test)
    pkg install python git
    pip install -r requirements.txt
    cp .env.example .env      # fill BOT_TOKEN and OWNER_ID, then save
    python bot.py

## Deploy on Heroku
1. Push this repo to GitHub (private).
2. Heroku: New app, Deploy tab, connect the repo, Deploy Branch.
3. Settings, Config Vars: add everything from .env.example (BOT_TOKEN, OWNER_ID,
   GEMINI_API_KEY, MONGODB_URI, UPI_ID).
4. Resources tab: switch ON the `worker`, switch OFF `web`.

MONGODB_URI is required on Heroku, otherwise data is lost on every restart.
Get a free one from MongoDB Atlas.

## Admin
- Owner: /admin, /addadmin ID, /perm ID users|stars|ban|broadcast|orders|stats, /rmadmin ID
- Add a book: send the PDF to the bot with caption `Title | price`
- Payments are checked by hand: approve only after the money is in your account.

Never commit .env or share your tokens.
