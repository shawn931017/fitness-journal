"""資料庫：sqlite3 單一檔案，所有查詢集中在這裡。"""
import re
import sqlite3
from collections import OrderedDict

from flask import current_app, g

import goals
import nutrition

SCHEMA = """
CREATE TABLE IF NOT EXISTS exercises (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    body_part   TEXT    NOT NULL,              -- 胸 / 背 / 腿 / 其他
    movement    TEXT    NOT NULL,              -- 動作，例如「上斜臥推」
    equipment   TEXT    NOT NULL,              -- 器材，例如「啞鈴」「上斜胸推機」
    per_hand    INTEGER NOT NULL DEFAULT 0,    -- 1 = 重量為單手重量（啞鈴）
    step        REAL    NOT NULL DEFAULT 2.5,  -- 加減按鈕每次調整的公斤數
    active      INTEGER NOT NULL DEFAULT 1,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    UNIQUE (movement, equipment)
);

-- 帳號：每個人各自的訓練、簡記、休息日與目標設定；動作清單與食物表大家共用
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    created_at    TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS user_settings (       -- 每個人的目標體重、身高、熱量方向…
    user_id INTEGER NOT NULL,
    key     TEXT    NOT NULL,
    value   TEXT,
    PRIMARY KEY (user_id, key)
);

CREATE TABLE IF NOT EXISTS sets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,              -- 誰的紀錄
    exercise_id INTEGER NOT NULL REFERENCES exercises(id),
    date        TEXT    NOT NULL,              -- YYYY-MM-DD（台灣時間）
    weight      REAL    NOT NULL,
    reps        INTEGER NOT NULL,
    is_warmup   INTEGER NOT NULL DEFAULT 0,
    is_demo     INTEGER NOT NULL DEFAULT 0,    -- 1 = 測試資料
    client_id   TEXT UNIQUE,                   -- 防止網路重送時重複寫入
    created_at  TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS daily (
    user_id     INTEGER NOT NULL,
    date        TEXT    NOT NULL,              -- 睡眠歸在起床日
    body_weight REAL,
    sleep_hours REAL,
    food        TEXT,                          -- 各餐合併成一句（估算、CSV 都讀這欄）
    meal_breakfast TEXT,                       -- 早餐
    meal_lunch     TEXT,                       -- 午餐
    meal_dinner    TEXT,                       -- 晚餐
    meal_night     TEXT,                       -- 宵夜
    meal_other     TEXT,                       -- 其他（點心、飲料、練後補充）
    is_demo     INTEGER NOT NULL DEFAULT 0,
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (user_id, date)
);

CREATE TABLE IF NOT EXISTS foods (              -- 食物營養表，數值皆為「每一單位」
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL UNIQUE,
    aliases     TEXT    NOT NULL DEFAULT '',   -- 逗號分隔的別名
    category    TEXT    NOT NULL DEFAULT '自訂',
    unit        TEXT    NOT NULL,              -- 顆 / 碗 / 個 / 杯 …
    grams       REAL,                          -- 每單位約幾公克（可空白，用於 200g 這類換算）
    kcal        REAL    NOT NULL,
    carb        REAL    NOT NULL,
    protein     REAL    NOT NULL,
    fat         REAL    NOT NULL,
    is_builtin  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS rest_days (           -- 刻意休息、不是忘了記
    user_id     INTEGER NOT NULL,
    date        TEXT    NOT NULL,
    is_demo     INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (user_id, date)
);

CREATE TABLE IF NOT EXISTS login_attempts (      -- 登入失敗次數，連錯太多次暫時鎖住該來源
    ip           TEXT PRIMARY KEY,
    fails        INTEGER NOT NULL DEFAULT 0,
    last_fail    REAL    NOT NULL DEFAULT 0,    -- time.time()
    locked_until REAL    NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS settings (            -- 舊版單人設定；升級時搬到 users / user_settings
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""

BODY_PARTS = ["胸", "背", "腿", "肩", "手臂", "其他"]

# (部位, 動作, 器材, 單手重量, 每次加減公斤)
DEFAULT_EXERCISES = [
    ("胸", "槓鈴臥推", "槓鈴", 0, 2.5),
    ("胸", "槓鈴臥推", "史密斯機", 0, 2.5),
    ("胸", "啞鈴臥推", "啞鈴", 1, 2),
    ("胸", "上斜臥推", "啞鈴", 1, 2),
    ("胸", "上斜臥推", "上斜胸推機", 0, 5),
    ("胸", "上斜臥推", "史密斯機", 0, 2.5),
    ("胸", "坐姿胸推", "胸推機", 0, 5),
    ("胸", "夾胸", "蝴蝶機", 0, 5),
    ("胸", "夾胸", "滑輪", 0, 2.5),
    ("胸", "雙槓撐體", "自體重", 0, 2.5),
    ("背", "引體向上", "自體重", 0, 2.5),
    ("背", "引體向上", "輔助機", 0, 5),
    ("背", "滑輪下拉", "下拉機", 0, 5),
    ("背", "坐姿划船", "滑輪", 0, 5),
    ("背", "坐姿划船", "划船機", 0, 5),
    ("背", "槓鈴划船", "槓鈴", 0, 2.5),
    ("背", "單臂划船", "啞鈴", 1, 2),
    ("背", "硬舉", "槓鈴", 0, 5),
    ("腿", "深蹲", "槓鈴", 0, 2.5),
    ("腿", "深蹲", "史密斯機", 0, 2.5),
    ("腿", "腿推", "推腿機", 0, 10),
    ("腿", "羅馬尼亞硬舉", "槓鈴", 0, 2.5),
    ("腿", "羅馬尼亞硬舉", "啞鈴", 1, 2),
    ("腿", "保加利亞分腿蹲", "啞鈴", 1, 2),
    ("腿", "腿伸展", "腿伸展機", 0, 5),
    ("腿", "腿彎舉", "腿彎舉機", 0, 5),
    ("腿", "提踵", "提踵機", 0, 5),
    # 肩：推（前束）、平舉（中束）、反向飛鳥／面拉（後束）
    ("肩", "肩推", "啞鈴", 1, 2),
    ("肩", "肩推", "槓鈴", 0, 2.5),
    ("肩", "肩推", "肩推機", 0, 5),
    ("肩", "肩推", "史密斯機", 0, 2.5),
    ("肩", "側平舉", "啞鈴", 1, 1),
    ("肩", "側平舉", "滑輪", 0, 2.5),
    ("肩", "側平舉", "側平舉機", 0, 5),
    ("肩", "前平舉", "啞鈴", 1, 1),
    ("肩", "反向飛鳥", "啞鈴", 1, 1),
    ("肩", "反向飛鳥", "蝴蝶機", 0, 5),
    ("肩", "面拉", "滑輪", 0, 2.5),
    ("肩", "直立划船", "滑輪", 0, 2.5),
    # 手臂：二頭（彎舉）、三頭（下壓、伸展）
    ("手臂", "二頭彎舉", "啞鈴", 1, 1),
    ("手臂", "二頭彎舉", "槓鈴", 0, 2.5),
    ("手臂", "二頭彎舉", "滑輪", 0, 2.5),
    ("手臂", "二頭彎舉", "二頭彎舉機", 0, 5),
    ("手臂", "錘式彎舉", "啞鈴", 1, 1),
    ("手臂", "牧師椅彎舉", "曲槓", 0, 2.5),
    ("手臂", "集中彎舉", "啞鈴", 1, 1),
    ("手臂", "三頭下壓", "滑輪", 0, 2.5),
    ("手臂", "過頭三頭伸展", "啞鈴", 0, 2),
    ("手臂", "過頭三頭伸展", "滑輪", 0, 2.5),
    ("手臂", "仰臥臂屈伸", "曲槓", 0, 2.5),
    ("手臂", "三頭後踢", "啞鈴", 1, 1),
    ("手臂", "窄距臥推", "槓鈴", 0, 2.5),
]


# ---------------------------------------------------------------- 連線

def get_db():
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DATABASE"])
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


MEAL_COLUMNS = [f"meal_{k}" for k in nutrition.MEAL_KEYS]


def _migrate_meals(conn):
    """舊版只有一個飲食欄位：補上分餐欄位，並把舊的一句話依「早餐／午餐…」拆進各餐。"""
    have = {r["name"] for r in conn.execute("PRAGMA table_info(daily)")}
    for col in MEAL_COLUMNS:
        if col not in have:
            conn.execute(f"ALTER TABLE daily ADD COLUMN {col} TEXT")
    rows = conn.execute(
        "SELECT rowid, food FROM daily WHERE food IS NOT NULL AND "
        + " AND ".join(f"{c} IS NULL" for c in MEAL_COLUMNS)
    ).fetchall()
    for r in rows:
        meals = nutrition.split_meals(r["food"])
        conn.execute(f"UPDATE daily SET {', '.join(f'{c} = ?' for c in MEAL_COLUMNS)} WHERE rowid = ?",
                     [meals[k] or None for k in nutrition.MEAL_KEYS] + [r["rowid"]])


# 舊版放在 settings 表、升級後改成每人一份的設定
USER_SETTING_KEYS = ["target_weight", "protein_per_kg", "goal_mode", "sex", "height_cm", "age", "activity",
                     "kcal_manual"]


def _columns(conn, table):
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


def _migrate_users(conn):
    """舊版只有一個帳號：把帳號搬到 users，現有的紀錄與目標設定都歸給這個帳號。

    重複執行不會有影響；還沒設定過帳號的舊資料會歸給之後第一個建立的帳號（編號 1）。
    """
    old = dict(conn.execute("SELECT key, value FROM settings").fetchall())
    if not conn.execute("SELECT 1 FROM users").fetchone() and old.get("password_hash"):
        conn.execute("INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, datetime('now'))",
                     (old.get("username") or "me", old["password_hash"]))
    first = conn.execute("SELECT MIN(id) FROM users").fetchone()[0] or 1
    for key in USER_SETTING_KEYS:
        if key in old:
            conn.execute("INSERT OR IGNORE INTO user_settings (user_id, key, value) VALUES (?, ?, ?)",
                         (first, key, old[key]))
    conn.execute(f"DELETE FROM settings WHERE key IN ({', '.join('?' * (len(USER_SETTING_KEYS) + 2))})",
                 USER_SETTING_KEYS + ["username", "password_hash"])

    if "user_id" not in _columns(conn, "sets"):
        conn.execute("ALTER TABLE sets ADD COLUMN user_id INTEGER")
    conn.execute("UPDATE sets SET user_id = ? WHERE user_id IS NULL", (first,))

    # daily、rest_days 的主鍵要從「日期」改成「帳號＋日期」，SQLite 只能重建表格
    if "user_id" not in _columns(conn, "daily"):
        cols = ["date", "body_weight", "sleep_hours", "food", *MEAL_COLUMNS, "is_demo", "updated_at"]
        conn.execute("ALTER TABLE daily RENAME TO daily_v1")
        conn.executescript(SCHEMA)  # 用新格式建立 daily
        conn.execute(f"INSERT INTO daily (user_id, {', '.join(cols)}) SELECT ?, {', '.join(cols)} FROM daily_v1",
                     (first,))
        conn.execute("DROP TABLE daily_v1")
    if "user_id" not in _columns(conn, "rest_days"):
        conn.execute("ALTER TABLE rest_days RENAME TO rest_days_v1")
        conn.executescript(SCHEMA)
        conn.execute("INSERT INTO rest_days (user_id, date, is_demo, created_at)"
                     " SELECT ?, date, is_demo, created_at FROM rest_days_v1", (first,))
        conn.execute("DROP TABLE rest_days_v1")

    conn.execute("DROP INDEX IF EXISTS idx_sets_ex_date")
    conn.execute("DROP INDEX IF EXISTS idx_sets_date")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sets_user_ex_date ON sets (user_id, exercise_id, date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sets_user_date ON sets (user_id, date)")


def init_db():
    conn = get_db()
    conn.executescript(SCHEMA)
    _migrate_meals(conn)
    _migrate_users(conn)
    # 預設動作：只補上還沒有的（同動作＋同器材），不動使用者改過或停用的
    conn.executemany(
        "INSERT OR IGNORE INTO exercises (body_part, movement, equipment, per_hand, step, sort_order)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        [(*row, i) for i, row in enumerate(DEFAULT_EXERCISES)],
    )
    # 內建食物：只補上還沒有的名稱，不覆蓋使用者改過的數值
    conn.executemany(
        "INSERT OR IGNORE INTO foods (category, name, aliases, unit, grams, kcal, carb, protein, fat, is_builtin)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
        nutrition.BUILTIN_FOODS,
    )
    conn.commit()


def init_app(app):
    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()


# ---------------------------------------------------------------- 登入失敗鎖定

def login_locked_until(ip, now):
    """還在鎖定中就回傳解鎖時間（time.time()），否則 None。"""
    row = get_db().execute("SELECT locked_until FROM login_attempts WHERE ip = ?", (ip,)).fetchone()
    return row["locked_until"] if row and row["locked_until"] > now else None


def record_login_failure(ip, now, max_fails, window, lock_seconds):
    """記一次失敗；window 秒內累積 max_fails 次就鎖 lock_seconds 秒。回傳 (剩幾次, 解鎖時間或 None)。"""
    conn = get_db()
    row = conn.execute("SELECT fails, last_fail FROM login_attempts WHERE ip = ?", (ip,)).fetchone()
    fails = (row["fails"] if row and now - row["last_fail"] <= window else 0) + 1
    locked = now + lock_seconds if fails >= max_fails else 0
    conn.execute(
        "INSERT INTO login_attempts (ip, fails, last_fail, locked_until) VALUES (?, ?, ?, ?)"
        " ON CONFLICT(ip) DO UPDATE SET fails = excluded.fails, last_fail = excluded.last_fail,"
        " locked_until = excluded.locked_until",
        (ip, 0 if locked else fails, now, locked))
    # 順手清掉很久以前的紀錄，表格不會一直長大
    conn.execute("DELETE FROM login_attempts WHERE last_fail < ? AND locked_until < ?", (now - 86400, now))
    conn.commit()
    return max(max_fails - fails, 0), (locked or None)


def clear_login_failures(ip):
    conn = get_db()
    conn.execute("DELETE FROM login_attempts WHERE ip = ?", (ip,))
    conn.commit()


# ---------------------------------------------------------------- 帳號

def uid():
    """目前登入的帳號編號。沒有登入就直接出錯，避免不小心讀到別人的資料。"""
    return g.user_id


def has_users():
    return get_db().execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None


def get_user(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def find_user(username):
    return get_db().execute("SELECT * FROM users WHERE username = ?", ((username or "").strip(),)).fetchone()


def list_users():
    return get_db().execute(
        "SELECT u.*, (SELECT COUNT(*) FROM sets s WHERE s.user_id = u.id AND s.is_demo = 0) AS n_sets,"
        " (SELECT MAX(date) FROM sets s WHERE s.user_id = u.id) AS last_date FROM users u ORDER BY u.id"
    ).fetchall()


def save_user(username, password_hash, now):
    """新增帳號，或幫已有的帳號換密碼。回傳 (帳號編號, 是否新建立)。"""
    conn = get_db()
    row = find_user(username)
    if row:
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, row["id"]))
        conn.commit()
        return row["id"], False
    new_id = conn.execute("INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
                          (username.strip(), password_hash, now)).lastrowid
    conn.commit()
    return new_id, True


def delete_user(user_id):
    """刪除帳號和他所有的紀錄（其他人的資料、共用的動作與食物表不受影響）。"""
    conn = get_db()
    for table in ("sets", "daily", "rest_days", "user_settings"):
        conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()


# ---------------------------------------------------------------- 設定（每人一份）

def get_setting(key, default=None):
    row = get_db().execute("SELECT value FROM user_settings WHERE user_id = ? AND key = ?", (uid(), key)).fetchone()
    return row["value"] if row else default


def set_setting(key, value):
    conn = get_db()
    conn.execute(
        "INSERT INTO user_settings (user_id, key, value) VALUES (?, ?, ?)"
        " ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value",
        (uid(), key, value),
    )
    conn.commit()
    g.pop("goal_profile", None)


def target_weight():
    try:
        return float(get_setting("target_weight", "80"))
    except ValueError:
        return 80.0


def protein_per_kg():
    try:
        return float(get_setting("protein_per_kg", "1.6"))
    except ValueError:
        return 1.6


def latest_body_weight(on_or_before):
    row = get_db().execute(
        "SELECT body_weight FROM daily WHERE user_id = ? AND body_weight IS NOT NULL AND date <= ?"
        " ORDER BY date DESC LIMIT 1",
        (uid(), on_or_before),
    ).fetchone()
    return row["body_weight"] if row else None


def weights_until(end):
    """[(日期, 體重)]，依日期遞增，含 end 當天。"""
    rows = get_db().execute(
        "SELECT date, body_weight FROM daily WHERE user_id = ? AND body_weight IS NOT NULL AND date <= ? ORDER BY date",
        (uid(), end)
    ).fetchall()
    return [(r["date"], r["body_weight"]) for r in rows]


# ---------------------------------------------------------------- 每日目標

def goal_profile():
    if "goal_profile" not in g:
        g.goal_profile = goals.load_profile(get_setting)
    return g.goal_profile


def targets_on(day):
    return goals.targets(goal_profile(), latest_body_weight(day))


# ---------------------------------------------------------------- 食物營養

def list_foods():
    return get_db().execute(
        "SELECT * FROM foods ORDER BY is_builtin, category, name"
    ).fetchall()


def food_index():
    """同一個請求內只建一次索引。"""
    if "food_index" not in g:
        g.food_index = nutrition.FoodIndex(list_foods())
    return g.food_index


def estimate(text):
    return nutrition.parse(text, food_index())


def estimate_meals(meals):
    """分餐估算（簡記頁用）：每餐各自小計。"""
    return nutrition.parse_meals(meals, food_index())


def meals_of(row):
    """daily 列 → {breakfast: …, lunch: …}；沒有紀錄回傳全空。"""
    if not row:
        return {k: "" for k in nutrition.MEAL_KEYS}
    meals = {k: row[f"meal_{k}"] or "" for k in nutrition.MEAL_KEYS}
    if not any(meals.values()) and row["food"]:
        meals = nutrition.split_meals(row["food"])
    return meals


CHIP_SPLIT_RE = re.compile(r"[、，,；;\n/／+＋]+")


def frequent_foods(start, end, skip_day=None, per_meal=4, min_count=2):
    """每一餐最近常寫的內容（原樣，例如「鍋貼20顆」），給簡記頁的快捷鍵用。

    只看真實紀錄（不含測試資料），至少出現 min_count 次才算「常吃」；同樣次數時較近吃的排前面。
    """
    rows = get_db().execute(
        f"SELECT date, {', '.join(MEAL_COLUMNS)} FROM daily WHERE user_id = ? AND is_demo = 0"
        " AND date BETWEEN ? AND ? AND date != ? ORDER BY date DESC", (uid(), start, end, skip_day or "")).fetchall()
    out = {}
    for key, col in zip(nutrition.MEAL_KEYS, MEAL_COLUMNS):
        counts, first_seen = {}, {}
        for i, r in enumerate(rows):
            for seg in CHIP_SPLIT_RE.split(r[col] or ""):
                seg = seg.strip()
                if not seg or len(seg) > 20:
                    continue
                counts[seg] = counts.get(seg, 0) + 1
                first_seen.setdefault(seg, i)
        ranked = sorted((s for s, n in counts.items() if n >= min_count), key=lambda s: (-counts[s], first_seen[s]))
        out[key] = ranked[:per_meal]
    return out


def estimates_between(start, end):
    """{日期: 估算結果}，只含有飲食短記的日子。"""
    return {d: estimate(r["food"]) for d, r in daily_between(start, end).items() if r["food"]}


# ---------------------------------------------------------------- 動作與器材

def get_exercise(ex_id):
    return get_db().execute("SELECT * FROM exercises WHERE id = ?", (ex_id,)).fetchone()


def list_exercises(active_only=True):
    sql = "SELECT * FROM exercises"
    if active_only:
        sql += " WHERE active = 1"
    sql += (" ORDER BY CASE body_part WHEN '胸' THEN 0 WHEN '背' THEN 1 WHEN '腿' THEN 2 WHEN '肩' THEN 3"
            " WHEN '手臂' THEN 4 ELSE 5 END, sort_order, id")
    return get_db().execute(sql).fetchall()


def variants_of(movement, active_only=True):
    sql = "SELECT * FROM exercises WHERE movement = ?"
    if active_only:
        sql += " AND active = 1"
    return get_db().execute(sql + " ORDER BY sort_order, id", (movement,)).fetchall()


def last_dates_by_exercise():
    rows = get_db().execute("SELECT exercise_id, MAX(date) AS d FROM sets WHERE user_id = ? GROUP BY exercise_id", (uid(),)).fetchall()
    return {r["exercise_id"]: r["d"] for r in rows}


def grouped_movements(active_only=True):
    """{部位: [ {movement, variants:[row...], last_date, default_id} ]}"""
    last = last_dates_by_exercise()
    groups = OrderedDict((bp, OrderedDict()) for bp in BODY_PARTS)
    for ex in list_exercises(active_only):
        bp = ex["body_part"] if ex["body_part"] in groups else "其他"
        mv = groups[bp].setdefault(ex["movement"], {"movement": ex["movement"], "variants": [], "last_date": None})
        mv["variants"].append(ex)
        d = last.get(ex["id"])
        if d and (mv["last_date"] is None or d > mv["last_date"]):
            mv["last_date"] = d
            mv["default_id"] = ex["id"]
    out = OrderedDict()
    for bp, mvs in groups.items():
        items = []
        for mv in mvs.values():
            mv.setdefault("default_id", mv["variants"][0]["id"])
            items.append(mv)
        if items:
            out[bp] = items
    return out


# ---------------------------------------------------------------- 逐組紀錄

def label_sets(rows):
    """依儲存順序編號：熱身組標「熱身」，正式組為第 1、2、3… 組。"""
    out, n = [], 0
    for r in rows:
        d = dict(r)
        if d["is_warmup"]:
            d["label"] = "熱身"
        else:
            n += 1
            d["label"] = f"第 {n} 組"
            d["work_no"] = n
        out.append(d)
    return out


def sets_on(ex_id, day):
    rows = get_db().execute(
        "SELECT * FROM sets WHERE user_id = ? AND exercise_id = ? AND date = ? ORDER BY id", (uid(), ex_id, day)
    ).fetchall()
    return label_sets(rows)


def previous_session(ex_id, before_day):
    row = get_db().execute(
        "SELECT MAX(date) AS d FROM sets WHERE user_id = ? AND exercise_id = ? AND date < ?", (uid(), ex_id, before_day)
    ).fetchone()
    if not row or not row["d"]:
        return None, []
    return row["d"], sets_on(ex_id, row["d"])


# ---------------------------------------------------------------- 個人紀錄（PR）
# 每台器材分開算（啞鈴和機器的重量不能比）。只看正式組：
# 比以前最重的還重 → 新紀錄；和最重的一樣重但做更多下 → 也是新紀錄。

def personal_record(ex_id, before_day=None):
    """最重的一組正式組（同重量取次數最多）；before_day 有值時只看那天以前。"""
    sql = "SELECT * FROM sets WHERE user_id = ? AND exercise_id = ? AND is_warmup = 0"
    args = [uid(), ex_id]
    if before_day:
        sql += " AND date < ?"
        args.append(before_day)
    return get_db().execute(sql + " ORDER BY weight DESC, reps DESC, date, id LIMIT 1", args).fetchone()


def _beats(s, best):
    return s["weight"] > best["weight"] or (s["weight"] == best["weight"] and s["reps"] > best["reps"])


def mark_prs(ex_id, day, labeled):
    """在某天的逐組紀錄標上 pr=True。第一次做這台器材那天不算（沒有可以打破的紀錄）。"""
    best = personal_record(ex_id, day)
    for s in labeled:
        s["pr"] = False
        if s["is_warmup"] or best is None:
            continue
        if _beats(s, best):
            s["pr"] = True
            s["beat"] = {"weight": best["weight"], "reps": best["reps"]}  # 被打破的舊紀錄
            best = s
    return labeled


def prs_between(start, end):
    """期間內打破紀錄的日子（首頁列表用），每台器材每天只列最後最好的那一組，新 → 舊。"""
    rows = get_db().execute(
        "SELECT DISTINCT s.exercise_id, s.date FROM sets s WHERE s.user_id = ? AND s.is_warmup = 0"
        " AND s.date BETWEEN ? AND ?", (uid(), start, end)).fetchall()
    out = []
    for r in rows:
        prs = [s for s in mark_prs(r["exercise_id"], r["date"], sets_on(r["exercise_id"], r["date"])) if s["pr"]]
        if prs:
            ex = get_exercise(r["exercise_id"])
            out.append({**prs[-1], "movement": ex["movement"], "equipment": ex["equipment"],
                        "per_hand": ex["per_hand"], "beat": personal_record(r["exercise_id"], r["date"])})
    out.sort(key=lambda s: (s["date"], s["id"]), reverse=True)
    return out


def get_set(set_id):
    return get_db().execute(
        "SELECT s.*, e.movement, e.equipment, e.per_hand, e.step FROM sets s"
        " JOIN exercises e ON e.id = s.exercise_id WHERE s.id = ? AND s.user_id = ?",  # 別人的紀錄一律查不到
        (set_id, uid()),
    ).fetchone()


def add_set(ex_id, day, weight, reps, is_warmup, client_id, now):
    conn = get_db()
    if client_id:
        dup = conn.execute("SELECT id FROM sets WHERE client_id = ? AND user_id = ?", (client_id, uid())).fetchone()
        if dup:
            return dup["id"]
    cur = conn.execute(
        "INSERT INTO sets (user_id, exercise_id, date, weight, reps, is_warmup, client_id, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (uid(), ex_id, day, weight, reps, int(is_warmup), client_id or None, now),
    )
    conn.execute("DELETE FROM rest_days WHERE user_id = ? AND date = ?", (uid(), day))  # 有練就不是休息日
    conn.commit()
    return cur.lastrowid


# ---------------------------------------------------------------- 休息日

def is_rest_day(day):
    return get_db().execute("SELECT 1 FROM rest_days WHERE user_id = ? AND date = ?", (uid(), day)).fetchone() is not None


def rest_days_between(start, end):
    rows = get_db().execute("SELECT date FROM rest_days WHERE user_id = ? AND date BETWEEN ? AND ?",
                            (uid(), start, end)).fetchall()
    return {r["date"] for r in rows}


def set_rest_day(day, on, now):
    conn = get_db()
    if on:
        conn.execute("INSERT OR IGNORE INTO rest_days (user_id, date, is_demo, created_at) VALUES (?, ?, 0, ?)",
                     (uid(), day, now))
    else:
        conn.execute("DELETE FROM rest_days WHERE user_id = ? AND date = ?", (uid(), day))
    conn.commit()


def training_days_between(start, end):
    rows = get_db().execute("SELECT DISTINCT date FROM sets WHERE user_id = ? AND date BETWEEN ? AND ?",
                            (uid(), start, end)).fetchall()
    return {r["date"] for r in rows}


def day_workout(day):
    """某天所有動作的逐組紀錄，依第一次記錄的先後排列。"""
    rows = get_db().execute(
        "SELECT s.*, e.movement, e.equipment, e.per_hand, e.body_part FROM sets s"
        " JOIN exercises e ON e.id = s.exercise_id WHERE s.user_id = ? AND s.date = ? ORDER BY s.id",
        (uid(), day),
    ).fetchall()
    groups = OrderedDict()
    for r in rows:
        groups.setdefault(r["exercise_id"], []).append(r)
    return [
        {"exercise_id": ex_id, "movement": rs[0]["movement"], "equipment": rs[0]["equipment"],
         "per_hand": rs[0]["per_hand"], "body_part": rs[0]["body_part"], "sets": label_sets(rs)}
        for ex_id, rs in groups.items()
    ]


# ---------------------------------------------------------------- 今日課表

def _main_part(counts):
    """{部位: [正式組數, 總組數]} → 正式組最多的部位（同分看總組數，再看部位順序）。"""
    if not counts:
        return None
    order = {bp: i for i, bp in enumerate(BODY_PARTS)}
    return max(counts, key=lambda bp: (counts[bp][0], counts[bp][1], -order.get(bp, 99)))


def main_parts_by_day(before_day):
    """before_day 之前每個訓練日的主要部位，新 → 舊。胸日順手練三頭也還是「胸日」。"""
    rows = get_db().execute(
        "SELECT s.date, e.body_part, SUM(1 - s.is_warmup) AS work, COUNT(*) AS n FROM sets s"
        " JOIN exercises e ON e.id = s.exercise_id WHERE s.user_id = ? AND s.date < ?"
        " GROUP BY s.date, e.body_part ORDER BY s.date DESC", (uid(), before_day)
    ).fetchall()
    by_day = OrderedDict()
    for r in rows:
        by_day.setdefault(r["date"], {})[r["body_part"]] = [r["work"], r["n"]]
    return OrderedDict((d, _main_part(c)) for d, c in by_day.items())


def main_part_of(workout):
    counts = {}
    for w in workout:
        c = counts.setdefault(w["body_part"], [0, 0])
        c[0] += sum(1 for s in w["sets"] if not s["is_warmup"])
        c[1] += len(w["sets"])
    return _main_part(counts)


# ---------------------------------------------------------------- 生活簡記

def get_daily(day):
    return get_db().execute("SELECT * FROM daily WHERE user_id = ? AND date = ?", (uid(), day)).fetchone()


def save_daily(day, body_weight, sleep_hours, meals, now):
    """meals：{breakfast, lunch, dinner, night, other}，也接受舊的一句話字串。"""
    if isinstance(meals, str):
        meals = nutrition.split_meals(meals)
    meals = {k: (meals.get(k) or "").strip() for k in nutrition.MEAL_KEYS}
    food = nutrition.combine_meals(meals)
    conn = get_db()
    if body_weight is None and sleep_hours is None and not food:
        conn.execute("DELETE FROM daily WHERE user_id = ? AND date = ?", (uid(), day))
    else:
        cols = ", ".join(MEAL_COLUMNS)
        conn.execute(
            f"INSERT INTO daily (user_id, date, body_weight, sleep_hours, food, {cols}, is_demo, updated_at)"
            f" VALUES (?, ?, ?, ?, ?, {', '.join('?' * len(MEAL_COLUMNS))}, 0, ?)"
            " ON CONFLICT(user_id, date) DO UPDATE SET body_weight = excluded.body_weight,"
            " sleep_hours = excluded.sleep_hours, food = excluded.food, "
            + ", ".join(f"{c} = excluded.{c}" for c in MEAL_COLUMNS)
            + ", is_demo = 0, updated_at = excluded.updated_at",
            (uid(), day, body_weight, sleep_hours, food or None, *[meals[k] or None for k in nutrition.MEAL_KEYS], now),
        )
    conn.commit()


def daily_between(start, end):
    rows = get_db().execute(
        "SELECT * FROM daily WHERE user_id = ? AND date BETWEEN ? AND ? ORDER BY date", (uid(), start, end)
    ).fetchall()
    return {r["date"]: r for r in rows}


def has_demo_data():
    conn = get_db()
    return any(conn.execute(f"SELECT 1 FROM {t} WHERE user_id = ? AND is_demo = 1 LIMIT 1", (uid(),)).fetchone()
               for t in ("sets", "daily", "rest_days"))


def clear_demo_data():
    conn = get_db()
    for t in ("sets", "daily", "rest_days"):  # 只清自己的測試資料
        conn.execute(f"DELETE FROM {t} WHERE user_id = ? AND is_demo = 1", (uid(),))
    conn.commit()
