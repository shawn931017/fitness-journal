"""快速檢查：用暫存資料庫把主要流程跑一遍。

python tests/smoke_test.py
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
tmp = tempfile.mkdtemp()
os.environ["FJ_DATABASE"] = os.path.join(tmp, "test.db")
os.environ["FJ_SECRET_KEY"] = "test"

from contextlib import contextmanager  # noqa: E402

from flask import g  # noqa: E402
from werkzeug.security import check_password_hash, generate_password_hash  # noqa: E402

import app as fj  # noqa: E402
import db  # noqa: E402

flask_app = fj.app
flask_app.config["TESTING"] = True
client = flask_app.test_client()
ok = 0


def check(cond, msg):
    global ok
    if not cond:
        raise AssertionError(msg)
    ok += 1


# 未登入一律導向登入頁
r = client.get("/")
check(r.status_code == 302 and "/login" in r.location, "未登入應導向 /login")
check(client.get("/manifest.webmanifest").status_code == 200, "manifest 應公開")

with flask_app.app_context():
    TESTER, _ = db.save_user("tester", generate_password_hash("password123"), "x")


@contextmanager
def as_user(user_id):
    """在 app context 裡以某個帳號的身分呼叫 db 函式。"""
    with flask_app.app_context():
        g.user_id = user_id
        yield

r = client.post("/login", data={"username": "tester", "password": "wrong"})
check("帳號或密碼不正確" in r.get_data(as_text=True), "錯誤密碼應失敗")
r = client.post("/login?next=/life", data={"username": "tester", "password": "password123"})
check(r.status_code == 302 and r.location.endswith("/life"), "登入後回到 next")

# 首頁與動作選單
check("尚未記錄" in client.get("/").get_data(as_text=True), "首頁顯示尚未記錄")
page = client.get("/log").get_data(as_text=True)
check("上斜臥推" in page, "預設動作")
check(">肩<" in page and ">手臂<" in page and "側平舉" in page and "三頭下壓" in page, "肩、手臂分類與動作")
with as_user(TESTER):
    n_ex = db.get_db().execute("SELECT COUNT(*) FROM exercises").fetchone()[0]
    db.init_db()  # 重複啟動不會重複新增預設動作
    check(db.get_db().execute("SELECT COUNT(*) FROM exercises").fetchone()[0] == n_ex, "預設動作不重複新增")

# 休息日
ts = fj.today().isoformat()
r = client.post(f"/rest/{ts}", data={"on": "1", "next": "/"})
check(r.status_code == 302, "標記休息日")
page = client.get("/").get_data(as_text=True)
check("休息日" in page and "改回「尚未記錄」" in page, "首頁顯示今天是休息日")
check('class="day rest"' in client.get("/log").get_data(as_text=True), "最近 7 天顯示「休」")
with as_user(TESTER):
    from datetime import date as _date
    mascot_state = fj.mascot.weekly_state(db.get_db(), fj.today(), TESTER)
    check(mascot_state["rest_days"] == 1 and not mascot_state["tired"], "休息日不讓小鈴變累")
from datetime import timedelta as _td  # noqa: E402
future = (fj.today() + _td(days=1)).isoformat()
r = client.post(f"/rest/{future}", data={"on": "1"}, follow_redirects=True)
check("不能標記未來" in r.get_data(as_text=True), "未來的日子不能標休息日")
client.post(f"/rest/{ts}", data={"on": "0"})
with as_user(TESTER):
    check(not db.is_rest_day(ts), "取消休息日")
    db.set_rest_day(ts, True, "x")

with as_user(TESTER):
    conn = db.get_db()
    db_ex = conn.execute("SELECT id FROM exercises WHERE movement='上斜臥推' AND equipment='啞鈴'").fetchone()["id"]
    mc_ex = conn.execute("SELECT id FROM exercises WHERE movement='上斜臥推' AND equipment='上斜胸推機'").fetchone()["id"]

page = client.get(f"/log/{db_ex}").get_data(as_text=True)
check("首次記錄" in page, "沒有紀錄時顯示首次記錄")

# 組間記錄（fetch）與重送去重
H = {"X-Requested-With": "fetch"}
r = client.post(f"/log/{db_ex}/sets", data={"weight": "10", "reps": "12", "is_warmup": "1", "client_id": "a"}, headers=H)
check(r.json["ok"] and r.json["next_label"] == "第 1 組", "熱身組不計入組數")
with as_user(TESTER):
    check(not db.is_rest_day(ts), "記了一組，休息日自動取消")
r = client.post(f"/rest/{ts}", data={"on": "1"}, follow_redirects=True)
check("已經有訓練紀錄" in r.get_data(as_text=True), "有訓練的日子不能標休息日")
r = client.post(f"/log/{db_ex}/sets", data={"weight": "20", "reps": "10", "client_id": "b"}, headers=H)
check(r.json["next_label"] == "第 2 組", "第二組")
r = client.post(f"/log/{db_ex}/sets", data={"weight": "20", "reps": "10", "client_id": "b"}, headers=H)
check(r.json["next_label"] == "第 2 組", "同一 client_id 重送不重複")
r = client.post(f"/log/{db_ex}/sets", data={"weight": "abc", "reps": "10"}, headers=H)
check(r.status_code == 400 and not r.json["ok"], "格式錯誤回 400")

# 換器材時畫面跟著改變
check("首次記錄" in client.get(f"/log/{mc_ex}").get_data(as_text=True), "另一台器材有自己的紀錄")

# 把今天的紀錄挪到昨天，確認「前次紀錄」查得到
with as_user(TESTER):
    from datetime import timedelta
    y = (fj.today() - timedelta(days=1)).isoformat()
    conn = db.get_db()
    conn.execute("UPDATE sets SET date = ?", (y,))
    conn.commit()
page = client.get(f"/log/{db_ex}").get_data(as_text=True)
check("單手 20 kg × 10 下" in page and "昨天" in page, "前次紀錄逐組顯示、啞鈴標單手")
check('value="20"' in page, "預填前次第一個正式組")

# 今日課表：昨天練胸（上斜臥推），前天練背（滑輪下拉 → 引體向上），今天還沒練
with as_user(TESTER):
    conn = db.get_db()
    pull = conn.execute("SELECT id FROM exercises WHERE movement='滑輪下拉' AND equipment='下拉機'").fetchone()["id"]
    chin = conn.execute("SELECT id FROM exercises WHERE movement='引體向上' AND equipment='自體重'").fetchone()["id"]
    d2 = (fj.today() - timedelta(days=2)).isoformat()
    for i, (ex_id, w) in enumerate([(pull, 40), (pull, 45), (chin, 0), (pull, 45)]):
        db.add_set(ex_id, d2, w, 8, False, f"plan-{i}", "x")
    check(list(db.main_parts_by_day(fj.today().isoformat()).items()) == [(y, "胸"), (d2, "背")], "每天的主要部位")
page = client.get("/log").get_data(as_text=True)
check("今日課表" in page and "背日" in page and "猜今天練背" in page, "沒練過的話猜最久沒練的部位")
check(page.index("滑輪下拉") < page.index("引體向上") and "3 組・最重 45 kg × 8" in page, "照上次的順序、列出上次的量")
r = client.get("/log?plan=胸")
check(r.status_code == 302, "手動換部位")
page = client.get("/log").get_data(as_text=True)
check("胸日" in page and "猜今天" not in page and '<span class="pill">0/1</span>' in page, "換成胸日課表")
check("下一個：上斜臥推" in client.get(f"/log/{pull}").get_data(as_text=True), "記錄頁提示課表的下一個動作")
client.post(f"/log/{mc_ex}/sets", data={"weight": "40", "reps": "10", "client_id": "plan-today"}, headers=H)
page = client.get("/log").get_data(as_text=True)
check('<span class="pill">1/1</span>' in page and "課表都完成了" in page, "換器材做同一個動作也算完成")
check("組間休息" in page and 'id="rest-timer"' in page, "休息倒數元件")
# 個人紀錄（PR）：昨天啞鈴上斜臥推最重是單手 20 kg × 10
def save(ex_id, w, reps, cid, warm=False):
    data = {"weight": str(w), "reps": str(reps), "client_id": cid}
    if warm:
        data["is_warmup"] = "1"
    return client.post(f"/log/{ex_id}/sets", data=data, headers=H).json


check(save(db_ex, 20, 10, "pr-1")["pr"] is None, "一樣的重量和次數不算新紀錄")
r = save(db_ex, 20, 11, "pr-2")
check(r["pr"] and "新紀錄" in r["pr"] and "之前最好 單手 20 kg × 10" in r["pr"], "同重量多做一下是新紀錄")
check(save(db_ex, 20, 11, "pr-2")["pr"], "重送同一組不會變成兩組")
check(save(db_ex, 30, 5, "pr-3", warm=True)["pr"] is None, "熱身組不算紀錄")
r = save(db_ex, 22, 8, "pr-4")
check(r["pr"] and "之前最好 單手 20 kg × 11" in r["pr"] and r["html"].count("is-pr") == 2, "加重是新紀錄，今天兩組都標 PR")
page = client.get(f"/log/{db_ex}").get_data(as_text=True)
check("個人紀錄" in page and "單手 22 kg × 8 下" in page, "記錄頁顯示個人紀錄")
with as_user(TESTER):
    check(not any(s["pr"] for s in db.mark_prs(mc_ex, ts, db.sets_on(mc_ex, ts))), "第一次做的器材沒有紀錄可破")
page = client.get("/").get_data(as_text=True)
check("最近的新紀錄" in page and "原本 單手 20 kg × 10" in page, "首頁列出最近的新紀錄（每天只列最好的一組）")

# 補記前幾天的訓練（開發者 12/18 自己試用時發現：原本只能記今天）
past = (fj.today() - timedelta(days=4)).isoformat()
older = (fj.today() - timedelta(days=9)).isoformat()
tomorrow = (fj.today() + timedelta(days=1)).isoformat()
with as_user(TESTER):
    bf_ex = db.get_db().execute("SELECT id FROM exercises WHERE movement = '腿推' OR body_part = '腿' ORDER BY id DESC LIMIT 1").fetchone()["id"]
    n_today = len(db.sets_on(bf_ex, ts))
    db.add_set(bf_ex, older, 50, 10, False, "bf-old", "x")
client.post(f"/rest/{past}", data={"on": "1"})
page = client.get(f"/log?date={past}").get_data(as_text=True)
check("正在補記" in page and f"/log/{bf_ex}?date={past}" in page and "取消休息日" in page, "選擇動作頁可以切到前幾天")
page = client.get(f"/log/{bf_ex}?date={past}").get_data(as_text=True)
check("正在補記" in page and f'name="date" value="{past}"' in page and "50 kg × 10 下" in page, "補記頁帶日期，前次紀錄是那天以前的")
r = client.post(f"/log/{bf_ex}/sets", data={"weight": "60", "reps": "8", "client_id": "bf-1", "date": past}, headers=H).get_json()
check(r["ok"] and r["pr"] is None and f"date%3D{past}" in r["html"], "補記儲存成功，不跳新紀錄提示，修改後會回到那天")
with as_user(TESTER):
    s = db.sets_on(bf_ex, past)
    check(len(s) == 1 and s[0]["weight"] == 60 and s[0]["created_at"][:10] == ts, "存在指定日期，建立時間保留真正輸入的時間")
    check(len(db.sets_on(bf_ex, ts)) == n_today and not db.is_rest_day(past), "今天不受影響；有練就不是休息日")
r = client.post(f"/log/{bf_ex}/sets", data={"weight": "60", "reps": "8", "date": past})
check(r.location.endswith(f"/log/{bf_ex}?date={past}"), "沒有 JavaScript 時也回到補記的那天")
page = client.get("/log").get_data(as_text=True)
check("正在補記" not in page and 'name="date"' not in client.get(f"/log/{bf_ex}").get_data(as_text=True), "平常記錄不帶日期")
for bad in (tomorrow, "abc"):
    client.post(f"/log/{bf_ex}/sets", data={"weight": "61", "reps": "5", "client_id": f"bf-{bad}", "date": bad}, headers=H)
with as_user(TESTER):
    check(len(db.sets_on(bf_ex, ts)) == n_today + 2 and not db.sets_on(bf_ex, tomorrow), "未來或錯誤的日期當成今天")
    conn = db.get_db()
    conn.execute("DELETE FROM sets WHERE exercise_id = ? AND (date IN (?, ?) OR client_id LIKE 'bf-%')", (bf_ex, past, older))
    conn.commit()
r = client.get(f"/log?date={past}&plan=胸")
check(f"date={past}" in r.location, "補記時換課表部位會留在那天")
check(f"/log?date={past}" in client.get(f"/day/{past}").get_data(as_text=True), "當天紀錄頁可以補記訓練")

# 生活簡記
r = client.post("/life", data={"body_weight": "75.4", "sleep_hours": "7", "food": "雞胸便當"})
check(r.status_code == 302, "簡記儲存")
check("已記錄" in client.get("/").get_data(as_text=True), "首頁標示已記錄")
r = client.post("/life", data={"body_weight": "999"}, follow_redirects=True)
check("體重請填" in r.get_data(as_text=True), "體重範圍檢查")

# 飲食估算
with as_user(TESTER):
    def est(text):
        return {(i["name"], round(i["servings"], 2)) for i in db.estimate(text)["items"]}, db.estimate(text)["unknown"]

    check(est("早餐蛋餅、午餐雞腿便當、晚餐鍋貼20顆")[0] == {("蛋餅", 1), ("雞腿便當", 1), ("鍋貼", 20)}, "基本拆解")
    check(est("兩碗白飯")[0] == {("白飯", 2)}, "數量在前")
    check(est("白飯半碗")[0] == {("白飯", 0.5)}, "半碗")
    check(est("滷肉飯加蛋")[0] == {("滷肉飯", 1), ("蛋", 1)}, "加蛋")
    check(est("雞胸肉200g")[0] == {("雞胸肉", 2)}, "公克換算")
    check(est("蛋餅三明治")[0] == {("蛋餅", 1), ("三明治", 1)}, "三明治的三不是數量")
    check(est("鍋貼一杯豆漿")[0] == {("鍋貼", 1), ("豆漿", 1)}, "數量留給下一個食物")
    check(est("麻辣燙、高蛋白一杯") == ({("高蛋白", 1)}, ["麻辣燙"]), "查不到列為未知")
    check(est("練完高蛋白、下午大杯豆漿")[1] == [], "時間與杯型的字不當成食物")
    check(est("咖哩烏龍麵")[0] == {("咖哩烏龍麵", 1)}, "咖哩烏龍麵是一道菜，不拆成咖哩飯＋烏龍麵")
    joined = db.estimate("咖哩拉麵")["items"]
    check(len(joined) == 2 and joined[1]["joined"] == "咖哩拉麵", "表裡沒有的組合：提醒可能是同一道菜")
    check(not db.estimate("滷肉飯加蛋")["items"][1]["joined"], "中間有「加」就不提醒")
    import nutrition  # noqa: E402
    check(nutrition.clean_unit("1碗") == "碗" and nutrition.clean_unit("一 份") == "份", "單位多打數字自動去掉")
    m = nutrition.split_meals("早餐蛋餅、豆漿，午餐雞腿便當，晚餐鍋貼20顆，宵夜鹽酥雞")
    check(m == {"breakfast": "蛋餅、豆漿", "lunch": "雞腿便當", "dinner": "鍋貼20顆", "night": "鹽酥雞", "other": ""},
          "舊的一句話依早午晚餐拆開")
    check(nutrition.split_meals("雞胸便當")["other"] == "雞胸便當", "沒寫哪一餐的放「其他」")
    e = db.estimate_meals(m)
    check([x["label"] for x in e["meals"]] == ["早餐", "午餐", "晚餐", "宵夜"]
          and round(e["total"]["kcal"]) == round(db.estimate(nutrition.combine_meals(m))["total"]["kcal"]),
          "分餐小計與合計一致")
    r = db.estimate("鍋貼20顆")
    check(round(r["total"]["kcal"]) == 1300 and round(r["total"]["protein"]) == 46, "熱量與蛋白質相乘")

# 受訪者 12/14 的回饋：家裡煮的、沒登記的外食算不出來
with as_user(TESTER):
    check(est("白飯一碗半")[0] == est("一碗半的白飯")[0] == est("白飯1.5碗")[0] == {("白飯", 1.5)}, "一碗半、1.5 碗都算 1.5 碗")
    check(est("白飯一整碗")[0] == {("白飯", 1)} and est("生米一整杯")[0] == {("生米", 1)}, "一整碗、一整杯")
    check(est("蛋餅.豆漿")[0] == {("蛋餅", 1), ("豆漿", 1)}, "句點仍可分隔食物")
    check(est("燒臘便當") == est("三寶飯") == ({("三寶便當", 1)}, []), "燒臘便當、三寶飯查得到")
    check(est("鴨腿飯") == ({("白飯", 1)}, ["鴨腿飯"]), "沒登記的○○飯：飯照算，但標示查不到")
    check(est("吃飯")[1] == est("兩碗飯")[1] == est("熱飯")[1] == [], "單純吃飯不誤報")
    r = db.estimate("日式便當")
    check(not r["unknown"] and "先用一般便當估" in r["items"][0]["note"], "沒登記的便當用一般便當估並註明")
    check(est("一坨菜") == (set(), ["菜"]), "只剩一個字也會說查不到，不默默略過")
    dinner = db.estimate("一坨雞肉、木耳紅蘿蔔炒肉、蔬菜1碗、白飯一碗半")
    check(not dinner["unknown"] and round(dinner["total"]["kcal"]) == 165 + 205 + 50 + 420, "受訪者的晚餐全部算得到")
    r = db.estimate("白飯1.5碗、雞肉1掌、紅肉0.5掌、蔬菜1.5碗、炒菜油2茶匙")
    check(not r["unknown"] and not any(i["note"] for i in r["items"])
          and abs(r["total"]["kcal"] - (420 + 165 + 112.5 + 75 + 90)) < 0.01, "份量面板產生的文字算得回來")
    check(est("雞肉兩個手掌")[0] == {("雞肉", 2)}, "手掌也可以用寫的")
    for name, _, unit, _, step in nutrition.PORTIONS:
        check(est(f"{name}{step:g}{unit}") == ({(name, step)}, []), f"份量欄位對得到食物表：{name}")
    # 12/20 回饋：份量估只能填飯，麵、蛋填不了 → 依食物代換表六大類補齊
    labels = {row[0] for row in nutrition.PORTIONS}
    check({"白飯", "麵條", "吐司", "根莖類", "雞肉", "魚肉", "紅肉", "蛋", "豆製品", "蔬菜", "水果", "牛奶"} <= labels,
          "份量面板涵蓋主食、肉魚蛋豆、菜、水果、奶")
    r = db.estimate("麵條1碗、蛋2顆、豆製品1掌、水果1碗、牛奶1杯、根莖類0.5碗、吐司1片、炒菜油2茶匙")
    check(not r["unknown"] and not any(i["note"] for i in r["items"])
          and round(r["total"]["kcal"]) == 280 + 150 + 225 + 60 + 150 + 105 + 80 + 90, "新的份量欄位產生的文字算得回來")
    check(est("一碗麵")[0] == est("麵1碗")[0] == est("油麵一碗")[0] == {("麵條", 1)}, "麵可以直接打字")
    check(est("鴨肉麵") == ({("麵條", 1)}, ["鴨肉麵"]), "沒登記的○○麵：麵照算，但標示查不到")
    check(est("牛肉麵")[0] == {("牛肉麵", 1)} and est("麵包")[0] == {("麵包", 1)}, "牛肉麵、麵包不會被當成一碗麵")
    for row in nutrition.BUILTIN_FOODS:
        kcal, carb, protein, fat = row[5:]
        if row[0] in ("家常菜", "份量估算") or "寶" in row[1]:
            check(abs(4 * carb + 4 * protein + 9 * fat - kcal) <= kcal * 0.12, f"熱量和三大營養素對得起來：{row[1]}")
r = client.post("/nutrition/preview", data={"breakfast": "", "lunch": "", "dinner": "滷蝦、白飯一碗", "night": "", "other": ""},
                headers=H).get_data(as_text=True)
check('data-portion-word="滷蝦"' in r and 'data-portion-meal="dinner"' in r, "查不到的菜可以直接改用份量估")
page = client.get("/life").get_data(as_text=True)
check('id="portion-panel"' in page and 'data-food="麵條"' in page and 'data-food="蛋"' in page
      and 'data-portion-step="1" aria-label="蛋加1顆"' in page, "簡記頁有份量面板，含麵、蛋（蛋一次加 1 顆）")

page = client.get("/life").get_data(as_text=True)
check("營養估算" in page and "健康餐盒" in page, "簡記頁顯示估算（舊版 food 欄位 → 其他）")
check('name="breakfast"' in page and 'name="night"' in page and 'value="雞胸便當"' in page, "簡記頁分成各餐欄位")
r = client.post("/life", data={"body_weight": "75.4", "sleep_hours": "7", "breakfast": "蛋餅、豆漿",
                               "lunch": "雞腿便當", "dinner": "", "night": "鹽酥雞", "other": "練完高蛋白一杯"})
check(r.status_code == 302, "分餐儲存")
# 常吃食物快捷鍵：只看真實紀錄、至少吃過 2 次
with as_user(TESTER):
    for i, (b, dn) in enumerate([("蛋餅、豆漿", "鍋貼20顆"), ("蛋餅、奶茶", "鍋貼20顆")], start=3):
        db.save_daily((fj.today() - timedelta(days=i)).isoformat(), None, None,
                      {"breakfast": b, "lunch": "", "dinner": dn, "night": "", "other": ""}, "x")
    db.save_daily((fj.today() - timedelta(days=5)).isoformat(), None, None,
                  {"breakfast": "豆漿", "lunch": "", "dinner": "", "night": "", "other": ""}, "x")
    conn = db.get_db()
    conn.execute("UPDATE daily SET is_demo = 1 WHERE date = ?", ((fj.today() - timedelta(days=5)).isoformat(),))
    conn.commit()
    chips = db.frequent_foods((fj.today() - timedelta(days=60)).isoformat(), fj.today().isoformat(), skip_day=ts)
    check(chips["breakfast"] == ["蛋餅"] and chips["dinner"] == ["鍋貼20顆"] and chips["lunch"] == [],
          "常吃食物：吃過 2 次以上、不含測試資料、照寫法原樣")
page = client.get("/life").get_data(as_text=True)
check('data-food="蛋餅"' in page and 'data-food="鍋貼20顆"' in page, "簡記頁顯示常吃快捷鍵")
with as_user(TESTER):
    conn = db.get_db()
    conn.execute("DELETE FROM daily WHERE date < ?", ((fj.today() - timedelta(days=2)).isoformat(),))
    conn.commit()
with as_user(TESTER):
    row = db.get_daily(fj.today().isoformat())
    check(row["meal_breakfast"] == "蛋餅、豆漿" and row["meal_dinner"] is None and row["meal_night"] == "鹽酥雞"
          and row["food"] == "早餐：蛋餅、豆漿；午餐：雞腿便當；宵夜：鹽酥雞；其他：練完高蛋白一杯",
          "各餐分欄存，也合併成一句供估算與 CSV 使用")
    check(round(db.estimate(row["food"])["total"]["kcal"]) == 280 + 240 + 850 + 550 + 120, "合併後估算正確")
page = client.get("/life").get_data(as_text=True)
check("宵夜" in page and 'class="nutri-meal"' in page, "簡記頁依餐別顯示小計")
r = client.post("/nutrition/preview", data={"breakfast": "咖哩拉麵", "lunch": "", "dinner": "", "night": "", "other": ""},
                headers=H)
check("加進食物表" in r.get_data(as_text=True), "試算時提醒黏在一起的食物")
client.post("/life", data={"body_weight": "75.4", "sleep_hours": "7", "food": "雞胸便當"})  # 還原成舊版格式的紀錄
check("今日飲食估算" in client.get("/").get_data(as_text=True), "首頁顯示今日估算")
r = client.post("/nutrition/preview", data={"food": "麻辣燙、白飯一碗"}, headers=H)
check("查不到" in r.get_data(as_text=True) and "280" in r.get_data(as_text=True), "即時試算")
r = client.post("/foods", data={"name": "麻辣燙", "unit": "碗", "kcal": "600", "carb": "60",
                                "protein": "25", "fat": "28", "next": "/life"})
check(r.status_code == 302 and r.location.endswith("/life"), "新增食物後回到簡記")
with as_user(TESTER):
    check(not db.estimate("麻辣燙")["unknown"], "新增後查得到")
r = client.post("/foods", data={"name": "麻辣燙", "unit": "碗", "kcal": "1", "carb": "1", "protein": "1", "fat": "1"},
                follow_redirects=True)
check("已經有" in r.get_data(as_text=True), "重複名稱")
r = client.post("/foods", data={"name": "怪東西", "unit": "碗", "kcal": "abc"}, follow_redirects=True)
check("請填寫" in r.get_data(as_text=True), "食物欄位檢查")
check(client.get("/foods").status_code == 200, "食物表頁")

# 每日目標：增重是下限、減重是上限、維持是範圍；蛋白質都是下限
import goals  # noqa: E402

prof = {"mode": "auto", "sex": "m", "height": 175, "age": 22, "activity": "1.55", "kcal_manual": None,
        "protein_per_kg": 1.6, "target_weight": 80}
tg = goals.targets(prof, 75.6)
check(tg["mode"] == "gain" and tg["maintenance"] == 2700 and tg["kcal"] == 3000 and tg["protein"] == 121,
      "自動判斷增重、維持熱量與建議值")
check(goals.resolve_mode(prof, 79.5) == "maintain" and goals.resolve_mode(prof, 82) == "lose", "自動判斷維持與減重")


def fake(kcal, protein, unknown=()):
    return {"items": [1], "unknown": list(unknown), "total": {"kcal": kcal, "protein": protein, "carb": 0, "fat": 0}}


c = goals.compare(fake(2500, 130), tg, in_progress=False)
check(c["kcal"]["state"] == "under" and c["kcal"]["text"] == "少了 500 kcal" and c["protein"]["state"] == "ok",
      "增重：熱量不足、蛋白質夠")
check(goals.compare(fake(2500, 80), tg, in_progress=True)["kcal"]["state"] == "progress", "今天還沒結束只顯示進度")
check(goals.compare(fake(2500, 80, ["麻辣燙"]), tg, False)["kcal"]["state"] == "unknown", "增重＋查不到：無法判斷")
check(goals.compare(fake(3100, 80, ["麻辣燙"]), tg, False)["kcal"]["state"] == "ok", "增重：已知部分就夠了")
check(goals.compare(fake(3600, 130), tg, False)["kcal"]["note"], "增重超過很多會溫和提醒")
lose = goals.targets(dict(prof, mode="lose"), 75.6)
check(lose["kcal"] == 2200, "減重 −500")
check(goals.compare(fake(2500, 130), lose, True)["kcal"]["state"] == "over", "減重：超過上限")
check(goals.compare(fake(2000, 130, ["麻辣燙"]), lose, False)["kcal"]["state"] == "unknown", "減重＋查不到：無法判斷")
check(goals.compare(fake(2000, 130), lose, False)["kcal"]["state"] == "ok", "減重：在上限內")
keep = goals.targets(dict(prof, mode="maintain"), 75.6)
check((keep["kcal_low"], keep["kcal_high"]) == (2430, 2970), "維持 ±10%")
check(goals.compare(fake(2600, 130), keep, False)["kcal"]["state"] == "ok", "維持：在範圍內")
check(goals.compare(fake(3100, 130), keep, False)["kcal"]["state"] == "over", "維持：超過範圍")
check(goals.targets(dict(prof, kcal_manual=2800), 75.6)["kcal"] == 2800, "手動熱量優先")
check(goals.targets(dict(prof, height=None), 75.6)["kcal"] is None, "沒填身高不算熱量")
days = ["2026-01-01", "2026-01-02", "2026-01-03"]
by_day = goals.targets_by_day(prof, days, [("2025-12-30", 70), ("2026-01-02", 72)])
check(by_day["2026-01-01"]["bw"] == 70 and by_day["2026-01-03"]["bw"] == 72, "每天用當時最近的體重")

page = client.get("/").get_data(as_text=True)
check("到設定填身高、年齡" in page and "至少 121" in page, "沒填身高時首頁仍比較蛋白質")
r = client.post("/settings", data={"target_weight": "80", "protein_per_kg": "1.6", "goal_mode": "auto",
                                   "sex": "m", "height_cm": "175", "age": "22", "activity": "1.55", "kcal_manual": ""})
check(r.status_code == 302, "儲存目標設定")
page = client.get("/settings").get_data(as_text=True)
check("現在：增重" in page and "至少 3000 kcal" in page, "設定頁顯示目標（體重 75.4）")
page = client.get("/").get_data(as_text=True)
check("增重目標" in page and "今天還沒結束" in page and "還差" in page, "首頁顯示今天進度")
r = client.post("/settings", data={"target_weight": "80", "protein_per_kg": "1.6", "age": "300"},
                follow_redirects=True)
check("年齡請填" in r.get_data(as_text=True), "目標設定欄位檢查")

# 測試資料、回顧圖表、當天詳情
r = client.post("/demo/seed", follow_redirects=True)
check("已加入測試資料" in r.get_data(as_text=True), "載入測試資料")
# 指定測試資料裡練最多次的動作；預設的「最近練過的動作」會隨執行日期而不同
with as_user(TESTER):
    demo_ex = db.get_db().execute(
        "SELECT exercise_id FROM sets WHERE is_demo = 1 GROUP BY exercise_id ORDER BY COUNT(*) DESC, exercise_id"
    ).fetchone()["exercise_id"]
for pick in ("1", "2", "top"):
    for days in ("30", "90", "all"):
        page = client.get(f"/review?exercise_id={demo_ex}&days={days}&pick={pick}").get_data(as_text=True)
        check('id="fig-train"' in page and 'id="fig-weight"' in page and 'id="fig-food"' in page,
              f"回顧圖表 {days}/{pick}")
page = client.get("/review?days=60").get_data(as_text=True)
check("這段期間的進步" in page, "列出進步紀錄")
check("吃夠了嗎" in page and "達標" in page, "回顧頁統計達標天數")
check("mark-" in client.get("/life").get_data(as_text=True), "簡記頁標示過去幾天有沒有吃夠")
check(client.get(f"/day/{y}?partial=1&exercise_id={db_ex}").status_code == 200, "當天詳情")
r = client.get("/vendor/plotly.min.js", headers={"Accept-Encoding": "gzip"})
check(r.status_code == 200 and r.headers.get("Content-Encoding") == "gzip", "plotly.js")

# 修改與刪除
with as_user(TESTER):
    sid = db.get_db().execute("SELECT id FROM sets WHERE is_demo = 0 ORDER BY id DESC").fetchone()["id"]
r = client.post(f"/sets/{sid}/edit", data={"date": y, "weight": "22", "reps": "9"})
check(r.status_code == 302, "修改")
r = client.post(f"/sets/{sid}/delete")
check(r.status_code == 302, "刪除")

# 匯出、設定、新增器材
csv_text = client.get("/export/sets.csv").get_data(as_text=True)
check(csv_text.startswith("﻿日期") and "測試資料" in csv_text, "CSV 匯出")
daily_csv = client.get("/export/daily.csv").get_data(as_text=True)
check("體重kg" in daily_csv and "估算蛋白質g" in daily_csv and "熱量判斷" in daily_csv, "生活 CSV 含營養估算與判斷")
check("休息日" in daily_csv and "早餐" in daily_csv and "宵夜" in daily_csv, "生活 CSV 含休息日與各餐")
check(client.get("/settings").status_code == 200, "設定頁")
r = client.post("/exercises/add", data={"body_part": "胸", "movement": "上斜臥推", "equipment": "上斜胸推機（2F）", "step": "5"})
check(r.status_code == 302 and "/log/" in r.location, "新增器材後進入記錄頁")
r = client.post("/demo/clear")
with as_user(TESTER):
    check(not db.has_demo_data(), "清除測試資料")
    check(db.get_db().execute("SELECT COUNT(*) FROM daily").fetchone()[0] == 1, "真實簡記保留")

# 登入鎖定：同一來源 15 分鐘內錯 5 次就鎖 15 分鐘，不影響其他來源
attacker = flask_app.test_client()
attacker.environ_base["REMOTE_ADDR"] = "10.0.0.9"
bad = {"username": "tester", "password": "nope"}
for i in range(4):
    r = attacker.post("/login", data=bad)
check(r.status_code == 200 and "再錯 1 次" in r.get_data(as_text=True), "快被鎖之前先提醒")
r = attacker.post("/login", data=bad)
check(r.status_code == 429 and "15 分鐘後再試" in r.get_data(as_text=True), "第 5 次錯誤後鎖住")
r = attacker.post("/login", data={"username": "tester", "password": "password123"})
check(r.status_code == 429, "鎖定中連正確密碼也不接受")
friend = flask_app.test_client()
friend.environ_base["REMOTE_ADDR"] = "10.0.0.7"
check(friend.post("/login", data={"username": "tester", "password": "password123"}).status_code == 302, "其他來源不受影響")
with as_user(TESTER):
    conn = db.get_db()
    conn.execute("UPDATE login_attempts SET locked_until = 1 WHERE ip = '10.0.0.9'")  # 假裝 15 分鐘過去
    conn.commit()
r = attacker.post("/login", data={"username": "tester", "password": "password123"})
check(r.status_code == 302, "時間到就能再登入")
with as_user(TESTER):
    check(db.get_db().execute("SELECT COUNT(*) FROM login_attempts").fetchone()[0] == 0, "登入成功清掉失敗紀錄")
os.environ["FJ_TRUST_PROXY"] = "1"
proxied = flask_app.test_client()
proxied.post("/login", data=bad, headers={"X-Real-IP": "203.0.113.5"})
os.environ.pop("FJ_TRUST_PROXY")
with as_user(TESTER):
    check(db.get_db().execute("SELECT ip FROM login_attempts").fetchone()["ip"] == "203.0.113.5", "主機代理後面用真正的來源 IP")

# 每日備份：只保留最近幾份，不碰資料夾裡其他檔案
import sqlite3  # noqa: E402

import backup  # noqa: E402

bdir = os.path.join(tmp, "backups")
os.makedirs(bdir)
for i in range(1, 6):
    open(os.path.join(bdir, f"fitness-2026-01-0{i}.db"), "w").close()
open(os.path.join(bdir, "notes.txt"), "w").close()
path, removed = backup.backup(os.environ["FJ_DATABASE"], bdir, keep=3)
left = sorted(os.listdir(bdir))
check(removed == ["fitness-2026-01-01.db", "fitness-2026-01-02.db", "fitness-2026-01-03.db"]
      and len([f for f in left if f.startswith("fitness-")]) == 3 and "notes.txt" in left, "備份只留最近幾份")
bconn = sqlite3.connect(path)
check(bconn.execute("SELECT COUNT(*) FROM sets").fetchone()[0] > 0, "備份檔是完整的資料庫")
bconn.close()
r = flask_app.test_cli_runner().invoke(args=["backup"])
check(r.exit_code == 0 and "已備份到" in r.output, "flask backup 指令")

attacker.post("/login", data=bad)
r = flask_app.test_cli_runner().invoke(args=["unlock"])
with as_user(TESTER):
    check(r.exit_code == 0 and db.get_db().execute("SELECT COUNT(*) FROM login_attempts").fetchone()[0] == 0,
          "flask unlock 解除鎖定")

# ---------------------------------------------------------------- 多人：各自的紀錄互不相通
runner = flask_app.test_cli_runner()
r = runner.invoke(args=["set-password", "--username", "friend", "--password", "friendpass1"])
check(r.exit_code == 0 and "已新增帳號" in r.output, "set-password 新增第二個帳號")
r = runner.invoke(args=["set-password", "--username", "壞 名字", "--password", "friendpass1"])
check(r.exit_code != 0 and "英文字母" in r.output, "帳號名稱檢查")
check("friend：0 組訓練" in runner.invoke(args=["list-users"]).output, "list-users")
friend = flask_app.test_client()
check(friend.post("/login", data={"username": "FRIEND", "password": "friendpass1"}).status_code == 302,
      "朋友登入（帳號不分大小寫）")
page = friend.get("/").get_data(as_text=True)
check("・friend" in page and "尚未記錄" in page and "最近的新紀錄" not in page, "朋友的首頁看不到 tester 的紀錄")
check("今日課表" not in friend.get("/log").get_data(as_text=True), "朋友沒有訓練紀錄就沒有課表")
with as_user(TESTER):
    tester_set = db.get_db().execute("SELECT id FROM sets WHERE user_id = ? LIMIT 1", (TESTER,)).fetchone()["id"]
    tester_sets = db.get_db().execute("SELECT COUNT(*) FROM sets WHERE user_id = ?", (TESTER,)).fetchone()[0]
check(friend.get(f"/sets/{tester_set}/edit").status_code == 404, "改不到別人的紀錄")
check(friend.post(f"/sets/{tester_set}/delete").status_code == 404, "刪不到別人的紀錄")
friend_csv = friend.get("/export/sets.csv").get_data(as_text=True)
check(friend_csv.count("\n") == 1, "朋友的 CSV 只有自己的（目前是空的）")
r = friend.post(f"/log/{db_ex}/sets", data={"weight": "8", "reps": "12", "client_id": "friend-1"}, headers=H)
check(r.json["ok"] and r.json["pr"] is None and "8 kg" in r.json["html"] and "22 kg" not in r.json["html"],
      "朋友記自己的一組，看不到 tester 今天的組，也不會拿 tester 的紀錄算 PR")
friend.post(f"/rest/{y}", data={"on": "1"})
friend.post("/life", data={"body_weight": "68", "sleep_hours": "", "breakfast": "飯糰"})
friend.post("/settings", data={"target_weight": "70", "protein_per_kg": "2", "goal_mode": "auto",
                               "sex": "", "height_cm": "", "age": "", "activity": "1.55", "kcal_manual": ""})
with as_user(TESTER):
    check(db.get_db().execute("SELECT COUNT(*) FROM sets WHERE user_id = ?", (TESTER,)).fetchone()[0] == tester_sets,
          "tester 的訓練不受影響")
    check(not db.is_rest_day(y) and db.target_weight() == 80 and db.get_daily(ts)["body_weight"] == 75.4,
          "休息日、目標體重、體重都是各自的")
page = client.get("/").get_data(as_text=True)
check("・tester" in page and "75.4" in page, "tester 的首頁不受朋友影響（體重還是自己的）")
r = friend.post("/demo/seed", follow_redirects=True)
with as_user(TESTER):
    check(not db.has_demo_data(), "朋友載入測試資料不會加到 tester 身上")
friend.post("/demo/clear")

# 改密碼：這台保持登入，其他裝置要重新登入
friend2 = flask_app.test_client()
friend2.post("/login", data={"username": "friend", "password": "friendpass1"})
r = friend.post("/account/password", data={"current": "wrong", "new": "newpass123", "confirm": "newpass123"},
                follow_redirects=True)
check("目前密碼不正確" in r.get_data(as_text=True), "改密碼要先輸入目前密碼")
r = friend.post("/account/password", data={"current": "friendpass1", "new": "newpass123", "confirm": "newpass12"},
                follow_redirects=True)
check("不一樣" in r.get_data(as_text=True), "兩次新密碼要一樣")
r = friend.post("/account/password", data={"current": "friendpass1", "new": "newpass123", "confirm": "newpass123"},
                follow_redirects=True)
check("已更改密碼" in r.get_data(as_text=True), "改密碼成功")
check(friend.get("/").status_code == 200, "改密碼的這台保持登入")
check(friend2.get("/").status_code == 302, "其他裝置的舊登入失效")
check(friend2.post("/login", data={"username": "friend", "password": "newpass123"}).status_code == 302, "新密碼可以登入")

# 刪除帳號：只刪他自己的資料
r = runner.invoke(args=["delete-user", "--username", "friend"], input="y\n")
check(r.exit_code == 0 and "已刪除" in r.output, "delete-user")
check(friend.get("/").status_code == 302, "帳號刪掉後登入失效")
with as_user(TESTER):
    conn = db.get_db()
    check(conn.execute("SELECT COUNT(*) FROM sets WHERE user_id = ?", (TESTER,)).fetchone()[0] == tester_sets
          and not conn.execute("SELECT 1 FROM daily WHERE user_id != ?", (TESTER,)).fetchone(),
          "刪帳號只刪他自己的紀錄")

# 舊的單人資料庫升級：原本的帳號、紀錄、目標設定都歸給第一個帳號
import sqlite3 as _sq  # noqa: E402

old_path = os.path.join(tmp, "old.db")
oc = _sq.connect(old_path)
oc.executescript("""
CREATE TABLE exercises (id INTEGER PRIMARY KEY AUTOINCREMENT, body_part TEXT NOT NULL, movement TEXT NOT NULL,
  equipment TEXT NOT NULL, per_hand INTEGER NOT NULL DEFAULT 0, step REAL NOT NULL DEFAULT 2.5,
  active INTEGER NOT NULL DEFAULT 1, sort_order INTEGER NOT NULL DEFAULT 0, UNIQUE (movement, equipment));
INSERT INTO exercises (body_part, movement, equipment) VALUES ('胸', '槓鈴臥推', '槓鈴');
CREATE TABLE sets (id INTEGER PRIMARY KEY AUTOINCREMENT, exercise_id INTEGER NOT NULL REFERENCES exercises(id),
  date TEXT NOT NULL, weight REAL NOT NULL, reps INTEGER NOT NULL, is_warmup INTEGER NOT NULL DEFAULT 0,
  is_demo INTEGER NOT NULL DEFAULT 0, client_id TEXT UNIQUE, created_at TEXT NOT NULL);
CREATE INDEX idx_sets_date ON sets (date);
INSERT INTO sets (exercise_id, date, weight, reps, created_at) VALUES (1, '2026-12-01', 60, 10, 'x');
CREATE TABLE daily (date TEXT PRIMARY KEY, body_weight REAL, sleep_hours REAL, food TEXT,
  is_demo INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL);
INSERT INTO daily (date, body_weight, food, updated_at) VALUES ('2026-12-01', 73, '早餐蛋餅，晚餐鍋貼20顆', 'x');
CREATE TABLE rest_days (date TEXT PRIMARY KEY, is_demo INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
INSERT INTO rest_days (date, created_at) VALUES ('2026-12-02', 'x');
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
""")
oc.execute("INSERT INTO settings VALUES ('username', 'oldme'), ('password_hash', ?), ('target_weight', '78')",
           (generate_password_hash("oldpass123"),))
oc.commit()
oc.close()
new_db = flask_app.config["DATABASE"]
flask_app.config["DATABASE"] = old_path
try:
    with flask_app.app_context():
        db.init_db()
        db.init_db()  # 重複執行也沒問題
        conn = db.get_db()
        me = db.find_user("oldme")
        g.user_id = me["id"]
        check(me and check_password_hash(me["password_hash"], "oldpass123"), "升級：舊帳號密碼搬到 users")
        check(conn.execute("SELECT user_id FROM sets").fetchone()[0] == me["id"]
              and db.get_daily("2026-12-01")["meal_dinner"] == "鍋貼20顆" and db.is_rest_day("2026-12-02"),
              "升級：舊的訓練、簡記（含分餐）、休息日歸給這個帳號")
        check(db.target_weight() == 78 and not conn.execute(
            "SELECT 1 FROM settings WHERE key IN ('password_hash', 'target_weight')").fetchone(), "升級：目標設定搬過去")
        g.user_id = me["id"] + 1  # 另一個人同一天也能有自己的簡記（主鍵是帳號＋日期）
        db.save_daily("2026-12-01", 60, None, "", "x")
        check(conn.execute("SELECT COUNT(*) FROM daily WHERE date = '2026-12-01'").fetchone()[0] == 2,
              "升級後不同帳號同一天各有一筆")
finally:
    flask_app.config["DATABASE"] = new_db
print(f"全部通過：{ok} 項檢查")
