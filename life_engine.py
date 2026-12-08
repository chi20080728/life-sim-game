"""
life_engine.py  —  理財人生模擬：核心遊戲引擎
================================================
這個檔案只負責「遊戲規則與計算」，完全不碰畫面。
之後不管介面做成 tkinter 或網頁，都是呼叫這裡的函式；
蒙地卡羅模擬也是直接呼叫這裡，不用開視窗就能自動跑幾百次。

金額單位：萬元（新台幣）

玩法流程（每年一回合，22 歲玩到 60 歲）：
    game = LifeGame()
    while not game.finished:
        info = game.begin_year()          # 1. 看新聞、指標、有沒有投資邀約
        d = Decisions(stock_pct=0.5, ...) # 2. 玩家做決策
        result = game.end_year(d)         # 3. 市場與事件結算
    print(game.ending)                    # 4. 結局

直接執行本檔案  (python life_engine.py)  會示範玩一局，
並用 5 種策略各跑 500 次，統計各種結局的機率。
"""

import random
from collections import Counter
from dataclasses import dataclass, field

# ======================================================================
# 一、可調整參數（想改難易度，直接改這一區就好）
# ======================================================================
START_AGE = 22
END_AGE = 60

TAX_RATE = 0.08             # 薪資所得稅與勞健保（簡化成一個比例）
LIVING_COST = 15.0          # 基本生活費 / 年（今天的物價）
RENT = 10.0                 # 租房 / 年（今天的物價）
BASE_HOUSE_PRICE = 650.0    # 一間小房子的價格（今天的物價）
DOWN_PAYMENT_RATE = 0.20    # 頭期款比例
BUY_FEE_RATE = 0.02         # 買房雜費
SELL_FEE_RATE = 0.03        # 賣房手續費
MORTGAGE_YEARS = 30         # 房貸年限
CREDIT_RATE = 0.08          # 現金不夠時，向銀行借的利率（卡債／信貸）
STUDENT_LOAN_RATE = 0.015   # 學貸利率
STUDENT_LOAN_PAYMENT = 3.0  # 學貸每年還款
STUDY_COST = 8.0            # 進修一年的花費
SAFE_WITHDRAW = 0.04        # 財富自由判定：資產每年可安全提領 4%
NORMAL_RETIRE_MULT = 12     # 普通退休：淨資產至少是每年退休開銷的 12 倍
RETIRE_EXTRA = 12.0         # 退休後多出來的休閒與醫療開銷 / 年（今天的物價）
NEWS_ACCURACY = 0.65        # 新聞說對景氣階段的機率（其餘是誤導）
SCAM_SUCCESS = 0.70         # 接受投資邀約後，真的是詐騙的機率
NOTHING_WEIGHT = 30         # 「平靜的一年」權重（越大事件越少）

# 四種景氣階段的參數
PHASES = {
    "boom": {
        "name": "景氣熱絡", "emoji": "🚀",
        "stock_mean": 0.14, "stock_vol": 0.15, "house_g": 0.08,
        "deposit": 0.015, "inflation": 0.025, "wage_adj": 0.02, "loan_rate": 0.026,
        "gdp": 4.5, "unemp": 3.3,
        "news": [
            "出口訂單創新高，企業喊缺人",
            "股市量價齊揚，投資人信心大增",
            "房市買氣火熱，預售屋一開賣就完銷",
        ],
    },
    "normal": {
        "name": "景氣平穩", "emoji": "🙂",
        "stock_mean": 0.07, "stock_vol": 0.14, "house_g": 0.03,
        "deposit": 0.0125, "inflation": 0.015, "wage_adj": 0.0, "loan_rate": 0.023,
        "gdp": 2.5, "unemp": 3.6,
        "news": [
            "經濟成長溫和，市場多空交錯",
            "央行維持利率不變，專家預期短期無大波動",
            "房市成交量持平，價格盤整",
        ],
    },
    "recession": {
        "name": "景氣衰退", "emoji": "📉",
        "stock_mean": -0.12, "stock_vol": 0.22, "house_g": -0.06,
        "deposit": 0.008, "inflation": 0.005, "wage_adj": -0.015, "loan_rate": 0.020,
        "gdp": -1.5, "unemp": 5.2,
        "news": [
            "多家企業宣布減班休息與裁員",
            "股市重挫，外資持續大幅賣超",
            "房市出現降價求售，成交量萎縮",
        ],
    },
    "inflation": {
        "name": "通膨高漲", "emoji": "🔥",
        "stock_mean": 0.02, "stock_vol": 0.18, "house_g": 0.05,
        "deposit": 0.025, "inflation": 0.055, "wage_adj": -0.005, "loan_rate": 0.030,
        "gdp": 1.5, "unemp": 4.0,
        "news": [
            "物價全面上漲，民生用品價格飆升",
            "央行為抑制通膨啟動升息",
            "原物料成本攀升，企業把成本轉嫁給消費者",
        ],
    },
}

# 景氣循環：下一年會變成哪個階段的機率
PHASE_TRANSITIONS = {
    "normal":    {"normal": 0.50, "boom": 0.25, "recession": 0.15, "inflation": 0.10},
    "boom":      {"boom": 0.45, "normal": 0.30, "inflation": 0.15, "recession": 0.10},
    "recession": {"recession": 0.30, "normal": 0.45, "boom": 0.15, "inflation": 0.10},
    "inflation": {"inflation": 0.30, "recession": 0.30, "normal": 0.35, "boom": 0.05},
}

# 每年出現投資詐騙邀約的機率（景氣好、人人想賺錢時最多）
OFFER_PROB = {"boom": 0.30, "normal": 0.12, "recession": 0.08, "inflation": 0.12}
OFFER_TEXTS = [
    "朋友神祕地說：「有個內線投資案，保證年報酬 20%，名額有限！」",
    "社群上有人私訊你：「老師帶單，跟著買穩賺不賠，先加我 LINE。」",
    "同事拉你加入一個高獲利投資群組：「這個月已經賺 30%，現在加入還來得及！」",
]


# ======================================================================
# 二、資料結構
# ======================================================================
@dataclass
class Background:
    """開局的隨機背景"""
    family: str         # 清寒 / 小康 / 富裕
    start_cash: float   # 起始存款
    student_loan: float  # 學貸
    start_salary: float  # 起薪（年）
    story: str


@dataclass
class Player:
    age: int = START_AGE
    cash: float = 0.0            # 存款（負數代表欠銀行的錢）
    stock: float = 0.0           # 股票市值
    owns_house: bool = False
    house_value: float = 0.0
    mortgage: float = 0.0        # 房貸餘額
    mortgage_rate: float = 0.0
    mortgage_payment: float = 0.0
    mortgage_years_left: int = 0
    student_loan: float = 0.0
    salary: float = 40.0         # 年薪
    health: float = 100.0
    happiness: float = 70.0
    skill: float = 30.0          # 職涯能力 0~100
    medical_ins: bool = False
    life_ins: bool = False
    married: bool = False
    spouse_income: float = 0.0
    kid_years: list = field(default_factory=list)  # 每個小孩還要養幾年
    scammed: bool = False
    scam_loss: float = 0.0


@dataclass
class Decisions:
    """玩家每年的決策"""
    stock_pct: float = 0.3      # 流動資產（存款＋股票）中，放股票的比例 0~1
    medical_ins: bool = False   # 今年要不要有醫療險
    life_ins: bool = False      # 今年要不要有壽險（意外失能理賠）
    buy_house: bool = False     # 買房
    sell_house: bool = False    # 賣房
    study: bool = False         # 進修
    leisure: int = 1            # 0 節儉  1 普通  2 享樂
    accept_offer: bool = False  # 接受投資邀約（只有出現邀約時才有效）


# ======================================================================
# 三、遊戲主體
# ======================================================================
class LifeGame:
    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.phase = "normal"
        self.cpi = 1.0            # 物價指數（累積通膨）
        self.house_index = 1.0    # 房價指數
        self.round = 0
        self.year_open = False
        self.finished = False
        self.ending = None
        self.info = None
        self.offer = None
        self.history = []         # 每年一筆，給圖表用

        self.background = self._make_background()
        b = self.background
        self.player = Player(cash=b.start_cash, student_loan=b.student_loan,
                             salary=b.start_salary)
        self._record_history()

    # ------------------------------------------------------------------
    # 開局背景
    # ------------------------------------------------------------------
    def _make_background(self):
        r = self.rng.random()
        if r < 0.30:
            family, cash, loan = "清寒", self.rng.uniform(1, 5), self.rng.uniform(30, 80)
            story = "你來自清寒家庭，靠學貸讀完大學，口袋裡沒什麼存款。"
        elif r < 0.80:
            family, cash, loan = "小康", self.rng.uniform(8, 25), self.rng.uniform(0, 40)
            story = "你來自小康家庭，家裡給了一點起步金，還有一些學貸要還。"
        else:
            family, cash, loan = "富裕", self.rng.uniform(40, 100), self.rng.uniform(0, 10)
            story = "你來自富裕家庭，起步比別人輕鬆，但人生的風險一樣會找上門。"
        salary = min(60.0, max(32.0, self.rng.gauss(42, 6)))
        return Background(family, round(cash, 1), round(loan, 1), round(salary, 1), story)

    # ------------------------------------------------------------------
    # 小工具
    # ------------------------------------------------------------------
    def net_worth(self):
        p = self.player
        return (p.cash + p.stock + (p.house_value - p.mortgage if p.owns_house else 0)
                - p.student_loan)

    def house_price(self):
        return BASE_HOUSE_PRICE * self.house_index

    def rent_now(self):
        return RENT * self.cpi * (self.house_index ** 0.5)

    def house_need_cash(self):
        price = self.house_price()
        return price * (DOWN_PAYMENT_RATE + BUY_FEE_RATE)

    def can_afford_house(self, margin=1.0):
        p = self.player
        return (not p.owns_house) and (p.cash + p.stock) >= margin * self.house_need_cash()

    def estimated_mortgage_payment(self):
        """如果今年買房，每年大概要還多少房貸"""
        loan = self.house_price() * (1 - DOWN_PAYMENT_RATE)
        r = max(0.02, PHASES[self.phase]["loan_rate"])
        return loan * r / (1 - (1 + r) ** (-MORTGAGE_YEARS))

    def house_payment_ok(self, ratio=0.35):
        """房貸＋維護，會不會超過家庭稅後收入的 ratio"""
        p = self.player
        income = (p.salary + (p.spouse_income if p.married else 0.0)) * (1 - TAX_RATE)
        cost = self.estimated_mortgage_payment() + 0.01 * self.house_price()
        return cost <= ratio * income

    def medical_premium(self):
        return (1.5 + 0.12 * (self.player.age - START_AGE)) * self.cpi

    def life_premium(self):
        return (1.2 + 0.05 * (self.player.age - START_AGE)) * self.cpi

    @staticmethod
    def _clamp(x, lo=0.0, hi=100.0):
        return max(lo, min(hi, x))

    def _record_history(self):
        p = self.player
        self.history.append({
            "age": p.age,
            "cash": p.cash,
            "stock": p.stock,
            "house_equity": (p.house_value - p.mortgage) if p.owns_house else 0.0,
            "student_loan": p.student_loan,
            "net_worth": self.net_worth(),
            "health": p.health,
            "happiness": p.happiness,
            "skill": p.skill,
            "phase": self.phase,
        })

    # ------------------------------------------------------------------
    # 每年開始：產生新聞、指標、邀約（玩家做決策前看到的資訊）
    # ------------------------------------------------------------------
    def begin_year(self):
        if self.finished:
            raise RuntimeError("遊戲已經結束了")
        if self.year_open:
            return self.info
        # 景氣階段轉換（第一年固定從平穩開始）
        if self.round > 0:
            probs = PHASE_TRANSITIONS[self.phase]
            self.phase = self.rng.choices(list(probs), weights=list(probs.values()))[0]

        ph = PHASES[self.phase]
        # 新聞：有 NEWS_ACCURACY 的機率說對，否則是誤導
        news = []
        for _ in range(2):
            if self.rng.random() < NEWS_ACCURACY:
                key = self.phase
            else:
                key = self.rng.choice([k for k in PHASES if k != self.phase])
            headline = self.rng.choice(PHASES[key]["news"])
            if headline not in news:
                news.append(headline)
        # 經濟指標：帶雜訊
        indicators = {
            "gdp": round(ph["gdp"] + self.rng.gauss(0, 1.0), 1),
            "cpi": round(ph["inflation"] * 100 + self.rng.gauss(0, 0.7), 1),
            "unemployment": round(ph["unemp"] + self.rng.gauss(0, 0.3), 1),
        }
        # 投資詐騙邀約
        p = self.player
        self.offer = None
        if p.age >= 24 and self.rng.random() < OFFER_PROB[self.phase]:
            self.offer = self.rng.choice(OFFER_TEXTS)

        self.info = {
            "age": p.age,
            "round": self.round + 1,
            "news": news,
            "indicators": indicators,
            "offer": self.offer,
            "house_price": self.house_price(),
            "house_need_cash": self.house_need_cash(),
            "can_buy_house": self.can_afford_house(),
            "house_payment_est": self.estimated_mortgage_payment(),
            "rent": self.rent_now(),
            "living_cost": LIVING_COST * self.cpi,
            "medical_premium": self.medical_premium(),
            "life_premium": self.life_premium(),
            "study_cost": STUDY_COST * self.cpi,
        }
        self.year_open = True
        return self.info

    # ------------------------------------------------------------------
    # 事件
    # ------------------------------------------------------------------
    def _pay_medical(self, base_cost):
        """醫療費：有醫療險自付 20%。回傳 (總費用, 自付)"""
        total = base_cost * self.cpi
        paid = total * (0.2 if self.player.medical_ins else 1.0)
        self.event_cost += paid
        return total, paid

    def _medical_text(self, total, paid):
        if self.player.medical_ins:
            return f"醫療費 {total:.1f} 萬，醫療險幫你扛了大部分，自付 {paid:.1f} 萬"
        return f"醫療費 {total:.1f} 萬，沒有醫療險，全部自己出"

    def _event_pool(self):
        """回傳 [(事件名稱, 權重, 處理函式)]，權重會依景氣、年齡、狀態調整"""
        p, age, phase, cpi = self.player, self.player.age, self.phase, self.cpi
        pool = []

        def add(name, weight, fn):
            if weight > 0:
                pool.append((name, weight, fn))

        # ---- 健康類 ----
        def minor_illness():
            p.health -= 4
            t, paid = self._pay_medical(2)
            return "小病看醫生。" + self._medical_text(t, paid)

        def surgery():
            p.health -= 12
            t, paid = self._pay_medical(35)
            return "住院開刀。" + self._medical_text(t, paid)

        def serious_illness():
            p.health -= 25
            self.income_factor = min(self.income_factor, 0.5)
            t, paid = self._pay_medical(120)
            return "確診重大疾病，需要長期治療，工作也受影響。" + self._medical_text(t, paid)

        def accident():
            p.health -= 15
            self.income_factor = min(self.income_factor, 0.6)
            t, paid = self._pay_medical(50)
            text = "發生意外受傷，休養了好一陣子。" + self._medical_text(t, paid)
            if p.life_ins:
                payout = 80 * cpi
                self.event_income += payout
                text += f"；壽險意外理賠 {payout:.1f} 萬入帳"
            else:
                text += "；沒有壽險，沒有理賠"
            return text

        add("小病", 14, minor_illness)
        add("住院手術", 3 + 0.12 * max(0, age - 30), surgery)
        add("重大疾病", (0.5 + 0.12 * max(0, age - 35)) if age >= 30 else 0, serious_illness)  # 30 歲前很少發生
        add("意外受傷", 1.5, accident)

        # ---- 工作類 ----
        def promotion():
            p.salary *= 1.08
            self.event_happy += 5
            return "表現亮眼獲得升遷，薪水調高 8%！"

        def layoff():
            self.income_factor = min(self.income_factor, 0.5)
            self.event_happy -= 8
            return "公司裁員，你被資遣了。今年只靠失業給付和打零工度日。"

        layoff_base = {"boom": 1, "normal": 3, "recession": 12, "inflation": 6}[phase]
        add("升遷加薪", 3 + p.skill / 15 + (3 if phase == "boom" else 0), promotion)
        add("被裁員", layoff_base * max(0.3, 1.5 - p.skill / 100), layoff)

        # ---- 人生里程碑 ----
        def marriage():
            self.event_cost += 25 * cpi
            p.married = True
            p.spouse_income = max(10.0, self.rng.gauss(30, 8)) * cpi
            self.event_happy += 10
            return f"你結婚了！婚禮花費 {25 * cpi:.1f} 萬，之後有雙薪，但家庭開銷也變多。"

        def birth():
            self.event_cost += 8 * cpi
            p.kid_years.append(22)
            self.event_happy += 8
            return f"家裡添了一個小寶貝！生產花費 {8 * cpi:.1f} 萬，之後每年要負擔育兒費用。"

        add("結婚", 6 if (not p.married and 25 <= age <= 40) else 0, marriage)
        add("生小孩", 6 if (p.married and len(p.kid_years) < 2 and age <= 42) else 0, birth)

        # ---- 一般生活事件 ----
        def family_need():
            self.event_cost += 15 * cpi
            self.event_happy -= 3
            return f"家人急需用錢，你資助了 {15 * cpi:.1f} 萬。"

        def windfall():
            self.event_income += 10 * cpi
            self.event_happy += 3
            return f"意外收到一筆獎金／紅包，共 {10 * cpi:.1f} 萬。"

        def repair():
            c = max(8 * cpi, 0.015 * p.house_value)
            self.event_cost += c
            return f"房子需要修繕（漏水、換設備），花了 {c:.1f} 萬。"

        def rent_hike():
            self.event_cost += 3 * cpi
            self.event_happy -= 2
            return f"房東通知漲租，多花 {3 * cpi:.1f} 萬。"

        def reunion():
            self.event_cost += 1 * cpi
            self.event_happy += 3
            return "老朋友聚會，聊得很開心。"

        def elder_care():
            self.event_cost += 25 * cpi
            self.event_happy -= 6
            return f"長輩需要照護，開銷 {25 * cpi:.1f} 萬，心情也很沉重。"

        add("家人急用錢", 6 if self.background.family == "清寒" else 3, family_need)
        add("意外之財", 3, windfall)
        add("房屋修繕", 6 if p.owns_house else 0, repair)
        add("房東漲租", 5 if not p.owns_house else 0, rent_hike)
        add("朋友聚會", 4, reunion)
        add("長輩照護", 4 if age >= 45 else 0, elder_care)

        # ---- 景氣專屬事件 ----
        def boom_bonus():
            self.event_income += 6 * cpi
            self.event_happy += 2
            return f"公司業績好，發了豐厚年終，多拿 {6 * cpi:.1f} 萬。"

        def inflation_shock():
            self.event_cost += 6 * cpi
            self.event_happy -= 2
            return f"物價飆漲，日常開銷多了 {6 * cpi:.1f} 萬。"

        def panic():
            self.event_happy -= 3
            p.health -= 2
            return "新聞天天唱衰，壓力大到睡不好。"

        add("年終豐厚", 6 if phase == "boom" else 0, boom_bonus)
        add("物價飆漲", 8 if phase == "inflation" else 0, inflation_shock)
        add("市場恐慌", 6 if phase == "recession" else 0, panic)
        return pool

    def _draw_events(self):
        pool = self._event_pool()
        chosen = []
        for _ in range(2):
            items = pool + [("(平靜)", NOTHING_WEIGHT, None)]
            total = sum(w for _, w, _ in items)
            r = self.rng.uniform(0, total)
            acc = 0
            pick = items[-1]
            for item in items:
                acc += item[1]
                if r <= acc:
                    pick = item
                    break
            if pick[2] is None:
                continue
            chosen.append(pick)
            pool = [x for x in pool if x[0] != pick[0]]
        return chosen

    # ------------------------------------------------------------------
    # 每年結算：套用決策 → 事件 → 市場 → 收支 → 狀態更新 → 檢查結局
    # ------------------------------------------------------------------
    def end_year(self, d):
        if not self.year_open:
            raise RuntimeError("請先呼叫 begin_year()")
        p = self.player
        ph = PHASES[self.phase]
        rng = self.rng
        logs = []
        events_out = []
        age_before = p.age

        # 決策防呆
        d.stock_pct = self._clamp(d.stock_pct, 0.0, 1.0)
        d.leisure = int(self._clamp(d.leisure, 0, 2))

        self.event_cost = 0.0
        self.event_income = 0.0
        self.event_happy = 0.0
        self.income_factor = 1.0
        expenses = {}

        # --- 1. 保險 ---
        p.medical_ins = bool(d.medical_ins)
        p.life_ins = bool(d.life_ins)
        premiums = 0.0
        if p.medical_ins:
            premiums += self.medical_premium()
        if p.life_ins:
            premiums += self.life_premium()
        expenses["保險費"] = premiums

        # --- 2. 房子 ---
        sold_this_year = False
        if d.sell_house and p.owns_house:
            proceeds = p.house_value * (1 - SELL_FEE_RATE) - p.mortgage
            p.cash += proceeds
            logs.append(f"🏠 賣掉房子，扣掉房貸與手續費後拿回 {proceeds:.1f} 萬。")
            p.owns_house = False
            p.house_value = p.mortgage = p.mortgage_payment = 0.0
            p.mortgage_years_left = 0
            sold_this_year = True
        if d.buy_house and not p.owns_house and not sold_this_year:
            if self.can_afford_house():
                price = self.house_price()
                need = self.house_need_cash()
                use_cash = min(max(p.cash, 0.0), need)
                p.cash -= use_cash
                p.stock -= (need - use_cash)
                p.owns_house = True
                p.house_value = price
                p.mortgage = price * (1 - DOWN_PAYMENT_RATE)
                p.mortgage_rate = max(0.02, ph["loan_rate"])
                n = MORTGAGE_YEARS
                r = p.mortgage_rate
                p.mortgage_payment = p.mortgage * r / (1 - (1 + r) ** (-n))
                p.mortgage_years_left = n
                logs.append(f"🏠 買下房子！總價 {price:.0f} 萬，房貸 {p.mortgage:.0f} 萬，"
                            f"利率 {r * 100:.1f}%，每年要還 {p.mortgage_payment:.1f} 萬。")
            else:
                logs.append("🏠 你想買房，但頭期款加雜費不夠，這次沒買成。")

        # --- 3. 進修 / 休閒 ---
        if d.study:
            gain = 6 * (1 - p.skill / 150)
            p.skill = self._clamp(p.skill + gain)
            p.health -= 1
            self.event_happy -= 3
            expenses["進修"] = STUDY_COST * self.cpi
            logs.append(f"📚 進修一年，職涯能力 +{gain:.1f}。")
        leisure_cost = [0.0, 3.0, 12.0][d.leisure] * self.cpi
        expenses["休閒娛樂"] = leisure_cost
        self.event_happy += [-3, 0, 4][d.leisure]
        if d.leisure == 0:
            p.health -= 3          # 完全不休息，過勞

        # --- 4. 投資邀約 ---
        if self.offer and d.accept_offer:
            liquid_pos = max(p.cash, 0.0) + p.stock
            invest = 0.5 * liquid_pos
            if invest > 1:
                from_cash = invest * max(p.cash, 0.0) / liquid_pos
                p.cash -= from_cash
                p.stock -= (invest - from_cash)
                if rng.random() < SCAM_SUCCESS:
                    p.scammed = True
                    p.scam_loss += invest
                    self.event_happy -= 12
                    logs.append(f"🎭 你投入 {invest:.1f} 萬……對方人間蒸發，這是一場詐騙！")
                else:
                    p.cash += invest * 1.10
                    logs.append(f"💰 你投入 {invest:.1f} 萬，這次竟然是真的，小賺 10%。運氣好而已。")
        elif self.offer:
            logs.append("🛡️ 你拒絕了那個「穩賺不賠」的投資邀約。")

        # --- 5. 調整股票比例（年初配置） ---
        liquid = p.cash + p.stock
        if liquid > 0:
            p.stock = liquid * d.stock_pct
            p.cash = liquid - p.stock

        # --- 6. 事件 ---
        for name, _, fn in self._draw_events():
            text = fn()
            events_out.append((name, text))

        # --- 7. 市場結算 ---
        stock_ret = max(-0.6, rng.gauss(ph["stock_mean"], ph["stock_vol"]))
        p.stock *= (1 + stock_ret)
        if p.cash > 0:
            p.cash *= (1 + ph["deposit"])
        else:
            p.cash *= (1 + CREDIT_RATE)
        house_g = rng.gauss(ph["house_g"], 0.04)
        self.house_index *= (1 + house_g)
        if p.owns_house:
            p.house_value *= (1 + house_g)

        # --- 8. 收入與支出 ---
        gross = p.salary * self.income_factor + (p.spouse_income if p.married else 0.0)
        net_income = gross * (1 - TAX_RATE) + self.event_income
        expenses["基本生活費"] = LIVING_COST * self.cpi + (6 * self.cpi if p.married else 0.0)
        if p.owns_house:
            interest = p.mortgage * p.mortgage_rate
            principal = max(0.0, min(p.mortgage, p.mortgage_payment - interest))
            p.mortgage -= principal
            p.mortgage_years_left -= 1
            if p.mortgage < 0.01 or p.mortgage_years_left <= 0:
                p.mortgage = 0.0
                p.mortgage_payment = 0.0
            expenses["房貸還款"] = interest + principal
            expenses["房屋稅與維護"] = 0.01 * p.house_value
        else:
            expenses["房租"] = self.rent_now()
        expenses["子女養育"] = len(p.kid_years) * 10 * self.cpi
        p.student_loan *= (1 + STUDENT_LOAN_RATE)
        pay = min(p.student_loan, STUDENT_LOAN_PAYMENT)
        p.student_loan -= pay
        expenses["學貸還款"] = pay
        expenses["醫療與事件支出"] = self.event_cost
        total_expenses = sum(expenses.values())
        p.cash += net_income - total_expenses

        # --- 9. 現金不夠：先賣股票，再賣房，最後變成負債 ---
        if p.cash < 0 and p.stock > 0:
            sell = min(p.stock, -p.cash)
            p.stock -= sell
            p.cash += sell
            logs.append(f"⚠️ 現金不足，被迫賣出 {sell:.1f} 萬的股票。")
        if p.cash < -0.5 * p.salary and p.owns_house:
            proceeds = p.house_value * 0.92 - p.mortgage
            p.cash += proceeds
            logs.append("⚠️ 資金斷裂，只好低價急售房子還債。")
            p.owns_house = False
            p.house_value = p.mortgage = p.mortgage_payment = 0.0
            p.mortgage_years_left = 0
        if p.cash < 0:
            logs.append(f"⚠️ 你向銀行借了 {-p.cash:.1f} 萬，利率高達 {CREDIT_RATE * 100:.0f}%。")

        # --- 10. 狀態更新：健康、幸福、能力、薪水 ---
        # 健康：會慢慢自己恢復（年輕恢復得快），但年紀大了會自然衰退
        if p.age < 40:
            rec, decay = 0.15, 0
        elif p.age < 50:
            rec, decay = 0.15, 1
        else:
            rec, decay = 0.10, 2
        if p.health > 0:
            p.health += rec * (100 - p.health) - decay
        if p.happiness < 20:
            p.health -= 3          # 長期不快樂也傷身
        p.health = min(100.0, p.health)

        h = self.event_happy
        if p.married:
            h += 1
        if p.owns_house:
            h += 1
        if p.cash < 0:
            h -= 4
        elif p.cash + p.stock > total_expenses:
            h += 1
        p.happiness = self._clamp(p.happiness + h + (65 - p.happiness) * 0.05)

        p.skill = self._clamp(p.skill + 1 * (1 - p.skill / 100))
        growth = 0.8 * ph["inflation"] + 0.005 + ph["wage_adj"] + p.skill / 100 * 0.015
        p.salary *= (1 + growth)
        if p.married:
            p.spouse_income *= (1 + 0.02 + ph["wage_adj"])
        p.kid_years = [y - 1 for y in p.kid_years if y - 1 > 0]
        self.cpi *= (1 + ph["inflation"])

        # --- 11. 年齡 + 紀錄 + 結局 ---
        year_phase = self.phase
        p.age += 1
        self.round += 1
        self.year_open = False
        self._record_history()
        self._check_end()

        result = {
            "age": age_before,
            "phase": year_phase,
            "phase_name": PHASES[year_phase]["name"],
            "stock_return": stock_ret,
            "house_growth": house_g,
            "income": net_income,
            "expenses": expenses,
            "total_expenses": total_expenses,
            "events": events_out,
            "logs": logs,
            "net_worth": self.net_worth(),
            "finished": self.finished,
            "ending": self.ending,
        }
        return result

    # ------------------------------------------------------------------
    # 結局判定
    # ------------------------------------------------------------------
    def retire_expense(self):
        p = self.player
        base = (LIVING_COST + RETIRE_EXTRA) * self.cpi   # 生活費 + 休閒 + 醫療
        housing = 0.01 * p.house_value if p.owns_house else self.rent_now()
        return base + housing

    def _mood_text(self):
        h = self.player.happiness
        if h >= 70:
            return "回頭看這一生，你過得很滿足。"
        if h >= 40:
            return "人生還算平順，只是偶爾覺得少了點什麼。"
        return "雖然走到了終點，但這一路過得很辛苦。"

    def _check_end(self):
        p = self.player
        nw = self.net_worth()
        if p.health <= 0:
            self._set_ending("early_death")
        elif p.cash < -2.0 * p.salary:
            self._set_ending("scam" if p.scammed else "broke", early=True)
        elif p.age >= END_AGE:
            exp = self.retire_expense()
            liquid = max(p.cash, 0) + p.stock
            if SAFE_WITHDRAW * liquid >= exp:
                key = "freedom"
            elif nw >= NORMAL_RETIRE_MULT * exp:
                key = "normal"
            else:
                key = "broke"
            if p.scammed and key in ("normal", "broke") and p.scam_loss > 0.2 * max(nw, 1):
                key = "scam"
            self._set_ending(key)

    def _set_ending(self, key, early=False):
        p = self.player
        nw = self.net_worth()
        titles = {
            "freedom": ("🏖️", "財富自由"),
            "normal": ("🏡", "普通退休"),
            "broke": ("💸", "破產／背債退休"),
            "early_death": ("💀", "工作狂早逝"),
            "scam": ("🎭", "被詐騙，晚景淒涼"),
        }
        emoji, title = titles[key]
        if key == "freedom":
            desc = ("你的資產每年產生的收入，已經超過一年的生活開銷，不用再為錢工作了。"
                    + self._mood_text())
        elif key == "normal":
            desc = "資產夠用，退休後的日子平穩安定，不算富裕，但也不用擔心下個月。" + self._mood_text()
        elif key == "broke":
            desc = (f"{p.age} 歲時資金見底，退休金不夠用，還揹著債務。"
                    "也許該早點學會分散風險、買好保險。" if early or nw < 0 else
                    "存款和資產撐不起退休後的開銷，晚年得靠打零工或子女幫忙。" + self._mood_text())
        elif key == "early_death":
            desc = (f"你在 {p.age} 歲時健康歸零。帳戶裡有 {nw:.0f} 萬，但人已經不在了。"
                    "錢是拿來過日子的，不是拿來被留下的。")
        else:
            desc = (f"那次「穩賺不賠」的投資讓你一次賠掉 {p.scam_loss:.0f} 萬，"
                    "後來的日子一直沒有補回來。天下沒有白吃的午餐。")
        self.ending = {
            "id": key, "emoji": emoji, "title": title, "desc": desc,
            "age": p.age, "net_worth": nw, "health": p.health,
            "happiness": p.happiness, "skill": p.skill,
        }
        self.finished = True

    def get_state(self):
        p = self.player
        return {
            "age": p.age, "cash": p.cash, "stock": p.stock,
            "house_value": p.house_value if p.owns_house else 0.0,
            "mortgage": p.mortgage, "student_loan": p.student_loan,
            "salary": p.salary, "health": p.health, "happiness": p.happiness,
            "skill": p.skill, "medical_ins": p.medical_ins, "life_ins": p.life_ins,
            "married": p.married, "kids": len(p.kid_years),
            "net_worth": self.net_worth(),
        }


# ======================================================================
# 四、示範策略 + 蒙地卡羅模擬（報告時的重點亮點）
# ======================================================================
def strategy_conservative(g, info):
    p = g.player
    return Decisions(
        stock_pct=0.15, medical_ins=p.age >= 25, life_ins=False, leisure=1,
        study=(p.age % 6 == 0 and p.skill < 60),
        buy_house=(not p.owns_house and p.age >= 32 and g.can_afford_house(1.5)
                   and g.house_payment_ok(0.35)),
    )


def strategy_balanced(g, info):
    p = g.player
    return Decisions(
        stock_pct=max(0.2, 0.7 - (p.age - START_AGE) * 0.012),
        medical_ins=p.age >= 25, life_ins=p.age >= 27, leisure=1,
        study=(p.age in (24, 28, 32, 36) and p.skill < 70),
        buy_house=(not p.owns_house and p.age >= 30 and g.can_afford_house(1.3)
                   and g.house_payment_ok(0.40)),
    )


def strategy_aggressive(g, info):
    p = g.player
    return Decisions(
        stock_pct=0.9, medical_ins=False, life_ins=False, leisure=2,
        buy_house=(not p.owns_house and p.age >= 26 and g.can_afford_house(1.0)
                   and g.house_payment_ok(0.55)),
        accept_offer=True,
    )


def strategy_workaholic(g, info):
    p = g.player
    return Decisions(
        stock_pct=0.6, medical_ins=False, life_ins=False, leisure=0,
        study=(p.skill < 90),
    )


def strategy_random(g, info):
    r = g.rng
    return Decisions(
        stock_pct=r.random(), medical_ins=r.random() < 0.5, life_ins=r.random() < 0.5,
        buy_house=r.random() < 0.2, sell_house=r.random() < 0.03,
        study=r.random() < 0.2, leisure=r.choice([0, 1, 2]),
        accept_offer=r.random() < 0.5,
    )


STRATEGIES = {
    "保守型": strategy_conservative,
    "均衡型": strategy_balanced,
    "積極型": strategy_aggressive,
    "工作狂": strategy_workaholic,
    "亂選型": strategy_random,
}


def play_full_game(strategy, seed=None):
    """讓電腦用某個策略自動玩完一局，回傳遊戲物件"""
    g = LifeGame(seed)
    while not g.finished:
        info = g.begin_year()
        g.end_year(strategy(g, info))
    return g


def simulate(strategy, n=500, seed=0):
    """蒙地卡羅：同一個策略跑 n 次，回傳各結局次數與每局淨資產"""
    counts = Counter()
    net_worths = []
    for i in range(n):
        g = play_full_game(strategy, seed=seed + i)
        counts[g.ending["id"]] += 1
        net_worths.append(g.ending["net_worth"])
    return counts, net_worths


if __name__ == "__main__":
    # --- 示範一：用「均衡型」玩一局，印出每年的重點 ---
    g = LifeGame(seed=7)
    b = g.background
    print(f"【開局背景】{b.story}")
    print(f"起始存款 {b.start_cash} 萬｜學貸 {b.student_loan} 萬｜起薪 {b.start_salary} 萬/年\n")
    while not g.finished:
        info = g.begin_year()
        res = g.end_year(strategy_balanced(g, info))
        evs = "、".join(n for n, _ in res["events"]) or "平靜"
        print(f"{res['age']}歲 {PHASES[res['phase']]['emoji']}{res['phase_name']} "
              f"股票 {res['stock_return'] * 100:+.0f}%｜事件：{evs}｜淨資產 {res['net_worth']:.0f} 萬")
    e = g.ending
    print(f"\n{e['emoji']} 結局：{e['title']}（{e['age']} 歲，淨資產 {e['net_worth']:.0f} 萬）")
    print(e["desc"])

    # --- 示範二：蒙地卡羅，各策略各跑 500 次 ---
    print("\n【蒙地卡羅模擬：各策略跑 500 次的結局機率】")
    names = {"freedom": "財富自由", "normal": "普通退休", "broke": "破產背債",
             "early_death": "早逝", "scam": "被詐騙"}
    for label, strat in STRATEGIES.items():
        counts, nws = simulate(strat, 500)
        parts = "  ".join(f"{names[k]} {counts[k] / 5:.0f}%" for k in names)
        nws.sort()
        print(f"{label}｜{parts}｜淨資產中位數 {nws[len(nws) // 2]:.0f} 萬")
