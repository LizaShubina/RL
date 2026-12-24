"""Стратегия «купить на хорошей новости раньше рынка».

Наблюдение. Многие новости заканчиваются двумя числами: план и факт недельного
показателя. Если у самой компании факт лучше плана, акция растёт. Если это цифры
соседней сети или конкурентов, знак обратный. Для расторгнутых договоров,
отмен, просрочек и доработок «меньше» значит «лучше»; для повторных заказов,
продлений, оплат в срок и заявок без доработки «лучше» значит «больше».
Вступительный сюжет новости и слухи без чисел бот не учитывает.

Проверка на истории. Слова и основные параметры настроены на validation 1-8.
На 25 днях train цена через 15 шагов после распознанной новости пошла в ожидаемую
сторону в 215 случаях из 238 (90%). Цена начинает меняться примерно через 6 шагов
после публикации, а заявка доходит за 1 шаг. Окно покупки выбрано по всем 37 дням:
7 шагов дают больше прибыли в среднем, чем 5, но и больший убыток в худший день.

Действия. После хорошей новости бот 7 шагов покупает заявками IOC не дороже цены
при публикации плюс 0,15% и через 30 шагов продаёт: к этому времени движение в
среднем достигает максимума, а более долгое удержание давало худший результат.
После плохой новости он продаёт то, что держит (коротких позиций нет).
В остальное время деньги лежат на счёте.

Расходы. Спред и две комиссии по 0,05% обычно меньше ожидаемого движения. Выкуп
в конце дня дороже (скидка 0,25%), поэтому позиции закрываются до закрытия.

Ограничение. Прогон по записанным стаканам не учитывает влияние своих заявок на
рынок, поэтому прибыль в нём, вероятно, завышена.
"""
import re

BUY_WINDOW = 7      # сколько шагов после новости покупать
HOLD = 30           # через сколько шагов после новости продавать
SLIPPAGE = 0.0015   # насколько дороже исходной цены готовы купить
MIN_GAP = 4.0       # минимальное расхождение плана и факта
SECTORS = {"#STROY": "Строительство", "#VNPRM": "Военная промышленность", "#RITL": "Ритейл",
           "#OBRZ": "Образование", "#RZVL": "Развлечения"}
TAGS = ["#GBLN", "#STDPSS", "#CHVKI", "#MTGLB", "#VZPTR", "#RMNT", "#FLPPN", "#IKSC",
        "#TNCPK", "#PSVYT", "#MEGA", "#SHLN", "#PRKSH", "#GNMVLR", "#HDBTK"]

FORECAST = r"прогноз|ждал|жда|ожида|план|залож|обещ|смет|расч[её]т"
ACTUAL = r"отч[её]т|реестр|итог|состави|факт|вышл|оказал|получил|по касс"


def parse_news(text):
    """Вернуть +1 (хорошо для компании из тегов), -1 (плохо) или 0 (не понятно)."""
    lines = text.strip().splitlines()
    body = " ".join(lines[:-1]).lower()
    found = list(re.finditer(r"(\d+(?:[.,]\d+)?)\s*%", body))
    if len(found) != 2:
        return 0
    values, roles, sentences = [], [], []
    previous = 0
    for m in found:
        clause = re.split(r"[.!?]\s", body[previous:m.start()])[-1]
        marks = [(x.start(), "F") for x in re.finditer(FORECAST, clause)]
        marks += [(x.start(), "A") for x in re.finditer(ACTUAL, clause)]
        roles.append(max(marks)[1] if marks else "?")
        values.append(float(m.group(1).replace(",", ".")))
        start = max(body.rfind(". ", 0, m.start()) + 1, 0)
        end = body.find(". ", m.end())
        sentences.append(body[start:end if end >= 0 else len(body)])
        previous = m.end()
    if roles[0] == roles[1]:
        return 0
    if roles[0] == "F" or roles[1] == "A":
        forecast, actual = values
    else:
        actual, forecast = values
    if abs(actual - forecast) < MIN_GAP:
        return 0

    metric = " ".join(sentences)
    if re.search(r"без доработ|без возврат|без жалоб|в срок", metric):
        polarity = 1
    elif re.search(r"отмен|возврат|жалоб|брак|просроч|расторг|расторж|доработ|опозда|долг|списан", metric):
        polarity = -1
    elif re.search(r"повторн|выручк|продаж|продл|заказ|оплат|посещ|прибыл|брон|заявок", metric):
        polarity = 1
    else:
        return 0

    sources = list(re.finditer(
        r"(?P<other>соседн\w+ (?:сет|точ|площад)\w*|конкур\w+|чуж\w+)|"
        r"(?P<own>(?:сво|наш)\w+ (?:сет|точ|площад|данн|цифр|касс)\w*)", body))
    if not sources:
        return 0
    owner = -1 if sources[-1].group("other") else 1
    return polarity * owner * (1 if actual > forecast else -1)


def init(meta):
    items = meta["instruments"]
    order = {"H": 0, "M": 1, "L": 2}
    return {
        "tick": {s: v["tick_size_kopecks"] for s, v in items.items()},
        "sector": {s: v["sector"] for s, v in items.items()},
        "rank": {s: order.get(v.get("liquidity"), 1) for s, v in items.items()},
        "max_position": meta["max_position"],
        "max_order": meta["max_order"],
        "duration": meta["duration_s"],
        "signals": {},   # акция -> {"start", "exit", "limit", "bought"}
        "exits": {},     # акция -> шаг, с которого продавать
    }


def targets(tags, state):
    result = []
    for tag in tags:
        if tag in TAGS:
            result.append("S%02d" % (TAGS.index(tag) + 1))
        elif tag in SECTORS:
            result += [s for s, v in state["sector"].items() if v == SECTORS[tag]]
        elif tag == "#IKNM":
            result += [s for s, r in state["rank"].items() if r == 0]
    return [s for s in dict.fromkeys(result) if s in state["tick"]]


def read_news(obs, state):
    step = obs["step"]
    for item in obs["news"]:
        lines = item["text"].strip().splitlines()
        sign = parse_news(item["text"])
        if not sign:
            continue
        for s in targets(re.findall(r"#[A-Z]+", lines[-1]), state):
            if sign < 0:
                state["signals"].pop(s, None)
                state["exits"][s] = step
                continue
            book = obs["books"][s]
            if not book["asks"] or not book["bids"]:
                continue
            ask, bid = book["asks"][0][0], book["bids"][0][0]
            last = state["duration"] - 13
            if step >= last:
                continue
            state["signals"][s] = {"start": step,
                                   "limit": max(ask, int((ask + bid) / 2 * (1 + SLIPPAGE))),
                                   "bought": 0}
            state["exits"][s] = max(step + 8, min(step + HOLD, state["duration"] - 6))


def in_flight(obs, side):
    """Объём заявок, которые отправлены, но ещё не дошли до биржи."""
    result = {}
    for item in obs.get("pending", []):
        c = item["command"]
        if c.get("type") == "PLACE" and c["side"] == side:
            result[c["symbol"]] = result.get(c["symbol"], 0) + c["qty_lots"]
    return result


def sell(obs, state):
    step = obs["step"]
    sent = in_flight(obs, "SELL")
    free = {s: q - sent.get(s, 0) for s, q in obs["portfolio"]["free_positions"].items()}
    closing = step >= state["duration"] - 6
    due = [s for s, q in free.items()
           if q > 0 and (closing or step >= state["exits"].get(s, 0))
           and obs["books"][s]["bids"]]
    if not due:
        return None
    s = max(due, key=lambda x: free[x] * obs["books"][x]["bids"][0][0] * state["tick"][x])
    bid = obs["books"][s]["bids"][0][0]
    # Берём цену на 0,1% ниже лучшей, чтобы заявка прошла и при небольшом сдвиге.
    price = max(obs["price_bands"][s][0], int(bid * (1 - SLIPPAGE)))
    return {"type": "PLACE", "symbol": s, "side": "SELL", "price_ticks": price,
            "qty_lots": min(free[s], state["max_order"]), "tif": "IOC"}


def buy(obs, state):
    step = obs["step"]
    cash = obs["portfolio"]["free_cash_kopecks"]
    positions = obs["portfolio"]["positions"]
    pending = obs["portfolio"]["pending_buys"]
    sent = in_flight(obs, "BUY")
    cash -= sum(int(q * signal["limit"] * state["tick"][s] * 1.001)
                for s, q in sent.items() for signal in [state["signals"].get(s)] if signal)
    active = [(v["bought"], state["rank"][s], s) for s, v in state["signals"].items()
              if step - v["start"] < BUY_WINDOW]
    for _, _, s in sorted(active):
        signal = state["signals"][s]
        asks = obs["books"][s]["asks"]
        low, high = obs["price_bands"][s]
        limit = min(signal["limit"], high)
        if not asks or asks[0][0] > limit:
            continue
        price = limit * state["tick"][s]
        cost = price + (price * 5 + 9999) // 10000
        available = sum(q for p, q in asks if p <= limit)
        qty = min(state["max_order"], available, cash // cost,
                  state["max_position"] - positions[s] - pending[s] - sent.get(s, 0))
        if qty < 1:
            continue
        signal["bought"] += qty
        return {"type": "PLACE", "symbol": s, "side": "BUY", "price_ticks": limit,
                "qty_lots": qty, "tif": "IOC"}
    return None


def act(obs, state):
    if obs["news"]:
        read_news(obs, state)
    command = sell(obs, state) or buy(obs, state) or {"type": "NOOP"}
    return command, state
