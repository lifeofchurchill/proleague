# Pro Clubs League

A Django site for a Pro Clubs league, built for Season 7 and every season after it.

**Public pages (no login):** home, league table, fixtures and results, player stats (Goal king, Assist king, top rated, MOTM, Golden glove, G+A, red cards), club pages, match pages, and a seasons archive.
**Admin only:** clubs, team sheets (PSNs), fixture draw, EA imports, integrity checks, forfeits.

Same stack as Kenkey Boys: Django, Neon Postgres, Vercel.

---

## 1. Run it on your laptop (10 minutes)

```bash
unzip proleague.zip
cd proleague

python -m venv .venv
# Windows:  .venv\Scripts\activate
# Mac/Linux: source .venv/bin/activate

pip install -r requirements.txt

cp .env.example .env          # Windows: copy .env.example .env
# open .env and set LEAGUE_NAME. Leave DATABASE_URL empty for now (uses SQLite)

python manage.py makemigrations league
python manage.py migrate
python manage.py createsuperuser
python manage.py test league   # should end with OK
python manage.py runserver
```

Open http://127.0.0.1:8000. To see every page filled with data, add a fake season:

```bash
python manage.py seed_demo            # 8 fake clubs, fixtures, results, one unregistered player
python manage.py seed_demo --delete   # remove it again
```

The fake results go through the real import code, so if the demo looks right, the importer works.
**Only run `seed_demo` on SQLite, never on the live Neon database.**

---

## 2. Set up Season 7 (admin: `/admin/`, Control room: `/control/`)

1. **Clubs** – Admin → Clubs → Add. Enter the name and the **EA club ID**.
   To find an ID, use Control room → *Find EA club ID*, or run `python manage.py find_club "Club Name"`.
   (If the search fails, open the link it shows in your browser. Each club in the list has a `clubId`.)
2. **Season** – Admin → Seasons → Add: number `7`, tick *Is current*, set the start date.
   The defaults already match your league: Sat and Sun (`5,6`), kick-offs `21:00,21:30`, home and away.
3. **Team sheets** – Control room → *+ Enter a club*. Pick Season 7 and the club, then paste the
   PSNs into *Quick add players*, one per line:
   ```
   Striker_99
   KeeperGH, Kofi, GK
   MidMaestro, , MID
   ```
   A PSN can only be on one club's sheet per season, and the site refuses duplicates.
4. **Draw fixtures** – Control room → *Draw fixtures* → pick the first match day → *Draw*.
   It's a random round-robin. You can redraw as often as you like until a result is entered.
   Each kick-off slot is one round, so every club plays at 21:00 and again at 21:30.

---

## 3. Match night

After the games (21:00 and 21:30 GMT), import the results. There are three ways, best first:

**A. From your laptop (most reliable)** – put the Neon `DATABASE_URL` in your `.env`, then run:
```bash
python manage.py import_results
```
This works the same way as the Kenkey Boys import. Your home internet connection is never blocked by EA.

**B. The button** – Control room → *Import from EA now*. This runs from Vercel's servers.
EA sometimes blocks cloud servers. If you see "EA request failed", use A or C.

**C. Paste** – Control room → open the game → *Paste EA data*. Open the EA link on your phone,
select all, copy, paste and save. Use this if a game was restarted after a disconnect and you
need to pick the right match.

### What the import does
- Saves the score and every player's goals, assists, rating, MOTM and clean sheet.
- The table and leaderboards update right away. They are calculated live and never stored.
- **Integrity check:** every PSN EA reports is matched against that club's team sheet.
  Any player who isn't registered, or is registered to another club, shows up in
  Control room → *Integrity* with two buttons:
  - **Award forfeit** – the club loses 3–0 (change this per season) and nobody's stats from that game count.
  - **Dismiss** – for a typo. Fix the PSN in the team sheet and the stats link up automatically.

### Other match tools (Control room → open a game)
Type a score by hand, award a forfeit for a no-show, reschedule, postpone, clear a result and re-import.

### Fully automatic imports (optional)
Set `IMPORT_KEY` (a long random string) in Vercel, then create a free job on cron-job.org that calls
`https://YOUR-SITE/control/cron-import/?key=YOUR_IMPORT_KEY` every 10 minutes from 21:00 to 23:00 on
Sat and Sun. This route has the same EA-blocking caveat as the button.

---

## 4. New season

Control room → *End of season* → tick the box → *Start the next season*. You can also use
Admin → Seasons → select Season 7 → action *Start the next season*.

- Season 7 is marked finished. Its table, results and stats **stay on the site** under *Seasons*,
  and in the season dropdown at the top of every page.
- Season 8 starts with the same clubs and, if you ticked the box, copies of their team sheets.
  Edit the sheets, then draw fixtures.

---

## 5. Deploy (Vercel + Neon, same as Kenkey Boys)

1. Create a new Neon project (or a new database in the existing one) and copy the connection string.
2. Push this folder to a new GitHub repo. `.env` is git-ignored on purpose.
3. Import the repo in Vercel and add these Environment Variables:
   | Name | Value |
   |---|---|
   | `SECRET_KEY` | a long random string |
   | `DATABASE_URL` | the Neon connection string |
   | `LEAGUE_NAME` | your league's name |
   | `DEBUG` | `False` |
   | `ALLOWED_HOSTS` | `.vercel.app` (add your domain if you get one) |
   | `CSRF_TRUSTED_ORIGINS` | `https://*.vercel.app` (add `https://yourdomain.com` too) |
4. From your laptop, with the Neon `DATABASE_URL` in `.env`, run:
   ```bash
   python manage.py migrate
   python manage.py createsuperuser
   ```
5. Deploy. CSS and the admin styling are served by WhiteNoise, so no build step is needed.
   If your Kenkey Boys `vercel.json` is different and works, use that one instead.

---

## Project map

```
config/settings.py            settings (all secrets come from env vars / .env)
league/models.py              Season, Club, SeasonTeam, RegisteredPlayer, Fixture,
                              PlayerMatchStat, IntegrityIssue, ImportLog
league/services/
  roundrobin.py               fixture draw maths (circle method) + kick-off slots
  fixtures.py                 saves the draw
  ea_client.py                talks to proclubs.ea.com
  ea_parser.py                EA JSON -> clean dicts (fix this if EA changes format)
  importer.py                 applies results, integrity check, forfeits, auto-import
  table_math.py / standings.py  league table
  leaderboards.py             goal king, assist king, ratings, MOTM, etc.
  seasons.py                  start next season
league/views.py               public pages
league/control_views.py       staff control room
league/admin.py               admin (incl. paste-a-team-sheet box)
league/management/commands/   import_results, find_club, seed_demo
league/tests/                 run with: python manage.py test league
```

## Rules built in (change in Admin → Seasons)
- 3 points for a win, 1 for a draw. Ties are split by goal difference, then goals scored, then wins.
- Forfeit score: 3–0.
- Top-rated board: minimum 3 games. This is relaxed automatically early in the season.
- Points deductions: Admin → Season teams → *Points deduction*.

---

## Update: cups, stadiums, match stats, search (v2)

**Cups** (Super Cup, knockout cups): Control room → *Cups* → **+ New cup**. Name it, then add its
games on the same page (stage e.g. `Final`, kick-off, home, away). Cup games import from EA like
league games, with the same integrity checks, but they **never count in the league table or league
stats**. Each cup has its own page with its own top scorers. A level cup game: type the shoot-out
in Control room → match → *Type the score / penalties*. The winner of the game whose stage is
`Final` is shown as the cup winner.

**Stadiums**: filled in automatically from EA on each club's first imported match. To fill them
all now (from your laptop): `python manage.py sync_stadiums`. Or type them in Admin → Clubs.

**Match stats**: every imported match shows team stats (shots, passes, pass accuracy, tackles,
saves, red cards, average rating). EA's full match data is saved too, so more stats (shots on
target, xG) can be added once EA's coded FC 27 events are decoded. To look at exactly what EA
sends: `python manage.py ea_dump <EA club ID>` saves the latest match to `ea_match_<id>.json`.

**Search**: the box in the header finds teams, stadiums, cups and this season's players.
