import requests
import json
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime


# =================== 只需要改这里 ===================

# 秒杀日期
SECKILL_DATE = "2026-06-12"

# 秒杀时间：可改为 "10:00:00" 或 "15:00:00"
SECKILL_TIME = "15:00:00"

# 是否先检查库存
# False：到点后直接提交购买请求
# True：先 check-available，有库存再提交 do-goods
CHECK_STOCK_BEFORE_BUY = False

# 抢购地域顺序：4 上海，8 北京，1 广州
TARGET_REGION_IDS = [4, 8, 1]

# 提前多少毫秒提交
# 0 表示到点提交；如果想提前 100ms，则改成 100
BUY_OFFSET_MS = 0

# 是否串行错峰下单
# True：一个地域一个地域请求，避免并发触发风控
SERIAL_BUY = True

# 每个地域之间错开多少毫秒
# 建议 300~800，不建议太低
REGION_REQUEST_GAP_MS = 600

# 下单接口超时时间
# 太长会卡住后续地域，建议 3~6 秒
BUY_TIMEOUT = 5

# 服务器时间同步采样次数
TIME_SYNC_SAMPLES = 5

# 距离秒杀多久后不再请求服务器时间，只用本地校准时间
# 最后阶段不再 HEAD，避免最后时间获取不够快
FINAL_NO_SERVER_TIME_MS = 15000

# 距离秒杀较远时，多久重新校准一次服务器时间，单位秒
RESYNC_INTERVAL_SECONDS = 30

# 检测到疑似风控/频控时是否停止继续请求
STOP_ON_RISK_CONTROL = True


# =================== 写死的活动参数 ===================

ACTIVITY_ID = 163657332947307
ACT_ID = 1843055693251603
GOODS_TYPE = "bundle_budget_mc_lg4_01"
BUSINESS_FROM = "lightningDeals"

# 不同场次对应的 business.id
BUSINESS_ID_MAP = {
    "2026-06-11 10:00:00": 23755,
    "2026-06-11 15:00:00": 23777,
    "2026-06-12 10:00:00": 23756,
    "2026-06-12 15:00:00": 23796,
}

# 轻量 4核4G3M 默认下单参数
DEFAULT_GOODS_PARAM = {
    "BlueprintId": "LINUX_UNIX",
    "area": 1,
    "ddocUnionConnect": 0,
    "goodsNum": 1,
    "imageId": "lhbp-eqora508",
    "scenario": "0",
    "timeSpanUnit": "12m",
    "zone": "",
    "regionId": 4,
    "type": "bundle_budget_mc_lg4_01",
}

REGION_MAP = {
    4: "上海",
    8: "北京",
    1: "广州",
}


# =================== 活动地址和接口 ===================

ACTIVITY_URL = (
    "https://cloud.tencent.com/act/pro/warmup-202606"
    "?fromSource=gwzcw.10216579.10216579.10216579"
    "&utm_medium=cpc"
    "&utm_id=gwzcw.10216579.10216579.10216579"
    "&msclkid=6b370ba9f89c1d21e93a6225d46c8044"
    "&page=featured-202604"
    "&s_source=https%3A%2F%2Fcloud.tencent.com%2Fact%2Fpro%2Fdouble12-2025"
    "#MS"
)

CHECK_AVAILABLE_URL = "https://act-api.cloud.tencent.com/dianshi/check-available"
DO_GOODS_URL = "https://act-api.cloud.tencent.com/dianshi/do-goods"

CN_TZ = timezone(timedelta(hours=8))

session = requests.Session()

# 服务器时间偏移量：服务器时间 - 本地时间
SERVER_TIME_OFFSET_MS = 0


# =================== Cookie / CSRF ===================

def calc_csrf_token(skey_value):
    """
    根据 cookie 中的 skey 计算 x-csrf-token。
    """
    hash_val = 5381

    for ch in skey_value:
        hash_val += (hash_val << 5) + ord(ch)
        hash_val &= 2147483647

    return str(hash_val)


def get_cookie_value(cookies, name):
    for cookie in cookies:
        if cookie.get("name") == name:
            return cookie.get("value")
    return None


def load_cookies_to_session():
    """
    从 cookies.json 加载 cookies，并计算 x-csrf-token。
    """
    try:
        with open("cookies.json", "r", encoding="utf-8") as f:
            cookies = json.load(f)
    except FileNotFoundError:
        raise RuntimeError("未找到 cookies.json，请先运行 get_cookies.py 获取登录后的 cookies")
    except json.JSONDecodeError:
        raise RuntimeError("cookies.json 格式错误，请重新运行 get_cookies.py")

    if not isinstance(cookies, list):
        raise RuntimeError("cookies.json 格式不正确，应该是 cookie 列表")

    for cookie in cookies:
        name = cookie.get("name")
        value = cookie.get("value")
        domain = cookie.get("domain", "")
        path = cookie.get("path", "/")

        if not name or value is None:
            continue

        session.cookies.set(
            name=name,
            value=value,
            domain=domain,
            path=path
        )

    skey = get_cookie_value(cookies, "skey")

    if not skey:
        raise RuntimeError("cookies.json 中没有找到 skey，请重新登录获取 cookies")

    csrf_token = calc_csrf_token(skey)

    print(f"✅ 已从 skey 计算 x-csrf-token：{csrf_token}")

    return csrf_token


csrf_token = load_cookies_to_session()

headers = {
    "x-csrf-token": csrf_token,
    "Content-Type": "application/json",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/141.0.0.0 Safari/537.36"
    ),
    "referer": ACTIVITY_URL,
    "origin": "https://cloud.tencent.com",
}


# =================== 业务参数 ===================

def get_seckill_time_str():
    return f"{SECKILL_DATE} {SECKILL_TIME}"


def get_business_id():
    seckill_time_str = get_seckill_time_str()

    business_id = BUSINESS_ID_MAP.get(seckill_time_str)

    if business_id is None:
        available_times = "\n".join(
            f"  - {k}: business.id={v}"
            for k, v in BUSINESS_ID_MAP.items()
        )

        raise RuntimeError(
            f"没有找到当前秒杀时间对应的 business.id：{seckill_time_str}\n"
            f"当前已写死的可选场次：\n{available_times}"
        )

    return business_id


BUSINESS_ID = get_business_id()


def build_check_data():
    return {
        "activity_id": ACTIVITY_ID,
        "goods": [
            {
                "act_id": ACT_ID,
                "region_id": TARGET_REGION_IDS
            }
        ],
        "preview": 0
    }


def build_do_data(region_id):
    goods_param = dict(DEFAULT_GOODS_PARAM)
    goods_param["regionId"] = region_id

    return {
        "activity_id": ACTIVITY_ID,
        "agent_channel": {
            "fromChannel": "",
            "fromSales": "",
            "isAgentClient": False,
            "fromUrl": ACTIVITY_URL
        },
        "business": {
            "id": BUSINESS_ID,
            "from": BUSINESS_FROM
        },
        "goods": [
            {
                "act_id": ACT_ID,
                "type": GOODS_TYPE,
                "goods_param": goods_param
            }
        ],
        "preview": 0
    }


# =================== 风控/频控判断 ===================

def is_risk_control_result(result):
    """
    判断返回结果是否疑似风控、频控、请求过快。
    命中后建议停止继续请求，避免越刷越严重。
    """
    if result is None:
        return False

    text = json.dumps(result, ensure_ascii=False).lower()

    keywords = [
        "风控",
        "频繁",
        "请求过快",
        "rate",
        "limit",
        "too many",
        "429",
        "captcha",
        "验证码",
        "risk",
        "安全",
    ]

    return any(keyword.lower() in text for keyword in keywords)


# =================== 库存检测 ===================

def check_available():
    check_data = build_check_data()

    try:
        resp = session.post(
            CHECK_AVAILABLE_URL,
            json=check_data,
            headers=headers,
            timeout=5
        )

        print(f"库存检查接口返回：{resp.text}")

        if resp.status_code == 429:
            print("⚠️ 库存检查触发 429，停止继续请求")
            return None

        resp.raise_for_status()
        result = resp.json()

    except Exception as e:
        print(f"❌ 库存检查接口调用失败：{str(e)}")
        return None

    if result.get("code") != 0 or result.get("msg") != "ok":
        print(f"❌ 库存检查接口返回异常：{json.dumps(result, ensure_ascii=False)}")
        return None

    goods_list = result.get("data", [])

    if not goods_list:
        print("❌ 库存检查接口 data 为空")
        return None

    goods_data = goods_list[0]

    if goods_data.get("available") != 1:
        print("❌ 商品整体不可购买或无库存")
        return None

    if goods_data.get("user_available") != 1:
        print("❌ 当前账号不满足购买条件")
        return None

    quota = goods_data.get("quota", {})

    for region_id in TARGET_REGION_IDS:
        region_name = REGION_MAP.get(region_id, f"未知地域 {region_id}")

        available = (
            quota
            .get(str(region_id), {})
            .get(GOODS_TYPE, {})
            .get("available", 0)
        )

        if available > 0:
            print(f"✅ 检测到 {region_name} region_id={region_id} 有库存")
            return region_id

    print("❌ 所有目标地域均无库存")
    return None


# =================== 下单 ===================

def buy_now(region_id):
    do_data = build_do_data(region_id)
    region_name = REGION_MAP.get(region_id, f"未知地域 {region_id}")

    try:
        resp = session.post(
            DO_GOODS_URL,
            json=do_data,
            headers=headers,
            timeout=BUY_TIMEOUT
        )

        print(f"🎯 核心购买接口返回 [{region_name} region_id={region_id}]：{resp.text}")

        if resp.status_code == 429:
            return {
                "code": 429,
                "msg": "HTTP 429 Too Many Requests",
                "raw_text": resp.text
            }

        try:
            result = resp.json()
        except Exception:
            result = {
                "code": resp.status_code,
                "msg": "响应不是 JSON",
                "raw_text": resp.text
            }

        return result

    except requests.exceptions.Timeout:
        print(f"❌ 核心购买接口超时，region_id={region_id}")
        return {
            "code": -1,
            "msg": "timeout"
        }

    except Exception as e:
        print(f"❌ 核心购买接口调用失败，region_id={region_id}，错误：{str(e)}")
        return {
            "code": -1,
            "msg": str(e)
        }


def buy_now_serial(region_ids):
    """
    串行错峰请求，避免多个地域同时提交。
    """
    for index, region_id in enumerate(region_ids):
        region_name = REGION_MAP.get(region_id, f"未知地域 {region_id}")

        print("=" * 80)
        print(f"🚀 开始提交第 {index + 1}/{len(region_ids)} 个地域：{region_name} region_id={region_id}")

        result = buy_now(region_id)

        if isinstance(result, dict) and result.get("code") == 0:
            print(f"🎉 抢购成功！地域：{region_name}，region_id={region_id}")
            return result

        print(f"❌ 地域 {region_name} region_id={region_id} 抢购失败：{result}")

        if STOP_ON_RISK_CONTROL and is_risk_control_result(result):
            print("⚠️ 检测到疑似风控/频控返回，停止继续请求，避免加重限制")
            return result

        if index < len(region_ids) - 1:
            sleep_seconds = REGION_REQUEST_GAP_MS / 1000
            print(f"⏳ 错开 {REGION_REQUEST_GAP_MS} ms 后请求下一个地域")
            time.sleep(sleep_seconds)

    return None


# =================== 时间处理 ===================

def fetch_server_time_offset_once():
    """
    获取一次服务器 Date，并计算：
    服务器时间 - 本地时间 = offset_ms

    HTTP Date 通常只有秒级精度，所以多采样取 RTT 最小的一次。
    """
    try:
        local_before_ms = int(time.time() * 1000)

        response = requests.head(
            ACTIVITY_URL,
            headers={
                "User-Agent": headers["User-Agent"],
                "referer": ACTIVITY_URL,
            },
            timeout=3,
            allow_redirects=True
        )

        local_after_ms = int(time.time() * 1000)

    except Exception as e:
        print(f"❌ 获取服务器时间失败：{str(e)}")
        return None

    server_time = response.headers.get("Date")

    if not server_time:
        print("❌ 未获取到服务器 Date 时间")
        return None

    try:
        server_dt = parsedate_to_datetime(server_time)

        if server_dt.tzinfo is None:
            server_dt = server_dt.replace(tzinfo=timezone.utc)

        server_dt = server_dt.astimezone(timezone.utc)
        server_ms = int(server_dt.timestamp() * 1000)

    except Exception:
        print(f"❌ 服务器时间格式解析失败：{server_time}")
        return None

    local_mid_ms = (local_before_ms + local_after_ms) // 2
    rtt_ms = local_after_ms - local_before_ms
    offset_ms = server_ms - local_mid_ms

    return {
        "server_ms": server_ms,
        "offset_ms": offset_ms,
        "rtt_ms": rtt_ms,
        "server_time": server_time,
    }


def sync_server_time(samples=TIME_SYNC_SAMPLES):
    """
    多次采样服务器时间，取 RTT 最小的一次作为校准值。
    """
    global SERVER_TIME_OFFSET_MS

    best = None

    for i in range(samples):
        item = fetch_server_time_offset_once()

        if item is not None:
            if best is None or item["rtt_ms"] < best["rtt_ms"]:
                best = item

        time.sleep(0.2)

    if best is None:
        raise RuntimeError("服务器时间同步失败，请检查网络或活动地址")

    SERVER_TIME_OFFSET_MS = best["offset_ms"]

    estimated_server_ms = get_estimated_server_time_ms()
    estimated_dt = datetime.fromtimestamp(
        estimated_server_ms / 1000,
        tz=CN_TZ
    )

    print("✅ 服务器时间校准完成")
    print(f"✅ 最优 RTT：{best['rtt_ms']} ms")
    print(f"✅ 时间偏移：{SERVER_TIME_OFFSET_MS} ms")
    print(f"✅ 估算北京时间：{estimated_dt.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]}")

    return SERVER_TIME_OFFSET_MS


def get_estimated_server_time_ms():
    """
    不再请求服务器，直接用本地时间 + offset 估算服务器时间。
    """
    return int(time.time() * 1000 + SERVER_TIME_OFFSET_MS)


def get_seckill_timestamp():
    seckill_dt = datetime.strptime(
        get_seckill_time_str(),
        "%Y-%m-%d %H:%M:%S"
    ).replace(tzinfo=CN_TZ)

    return int(seckill_dt.timestamp() * 1000)


def format_ms_time(timestamp_ms):
    dt = datetime.fromtimestamp(timestamp_ms / 1000, tz=CN_TZ)
    return dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


# =================== 主程序 ===================

if __name__ == "__main__":
    print("🚀 启动腾讯云抢购脚本...")

    seckill_time_str = get_seckill_time_str()
    seckill_timestamp = get_seckill_timestamp()

    print(f"🎯 秒杀时间：{seckill_time_str}")
    print(f"🎯 秒杀时间戳：{seckill_timestamp}")
    print(f"🎯 activity_id：{ACTIVITY_ID}")
    print(f"🎯 act_id：{ACT_ID}")
    print(f"🎯 goods_type：{GOODS_TYPE}")
    print(f"🎯 business.id：{BUSINESS_ID}")
    print(f"🎯 目标地域：{TARGET_REGION_IDS}")
    print(f"🎯 是否先检查库存：{CHECK_STOCK_BEFORE_BUY}")
    print(f"🎯 串行错峰：{SERIAL_BUY}")
    print(f"🎯 地域请求间隔：{REGION_REQUEST_GAP_MS} ms")
    print(f"🎯 提前提交：{BUY_OFFSET_MS} ms")

    # 启动时同步一次服务器时间
    sync_server_time()

    last_resync_time = time.time()
    last_log_time = 0

    while True:
        current_time = get_estimated_server_time_ms()
        remaining_ms = seckill_timestamp - current_time
        remaining_seconds = remaining_ms / 1000

        # 距离较远时，低频重新校准服务器时间
        # 最后 FINAL_NO_SERVER_TIME_MS 内不再请求服务器时间，避免最后阶段变慢
        if remaining_ms > FINAL_NO_SERVER_TIME_MS:
            if time.time() - last_resync_time >= RESYNC_INTERVAL_SECONDS:
                print("🔄 距离秒杀还较远，低频重新校准服务器时间")

                try:
                    sync_server_time(samples=3)
                    last_resync_time = time.time()
                except Exception as e:
                    print(f"⚠️ 重新校准失败，继续使用旧偏移：{str(e)}")

        # 到点提交
        if remaining_ms <= BUY_OFFSET_MS:
            print("=" * 80)
            print("秒杀开始！")
            print(f"🚀 当前估算服务器时间：{format_ms_time(current_time)}")
            print(f"🚀 目标秒杀时间：{seckill_time_str}")
            print("=" * 80)

            if CHECK_STOCK_BEFORE_BUY:
                available_region_id = check_available()

                if available_region_id:
                    buy_now(available_region_id)
                else:
                    print("❌ 当前商品未开放、无库存或账号无购买资格，暂不提交购买请求")
            else:
                if SERIAL_BUY:
                    buy_now_serial(TARGET_REGION_IDS)
                else:
                    # 不建议使用并发，这里保留开关但不实现并发
                    print("⚠️ 当前版本建议使用 SERIAL_BUY=True，已自动改为串行错峰请求")
                    buy_now_serial(TARGET_REGION_IDS)

            break

        # 控制日志频率，避免最后阶段疯狂刷屏影响性能
        now = time.time()

        if remaining_ms > 10000:
            log_interval = 3
        elif remaining_ms > 3000:
            log_interval = 1
        elif remaining_ms > 1000:
            log_interval = 0.3
        else:
            log_interval = 0.1

        if now - last_log_time >= log_interval:
            print(
                f"⏳ 当前估算服务器时间：{format_ms_time(current_time)}，"
                f"距离秒杀还有 {remaining_seconds:.3f} 秒"
            )
            last_log_time = now

        # 睡眠策略
        if remaining_ms > 30000:
            time.sleep(5)
        elif remaining_ms > 10000:
            time.sleep(1)
        elif remaining_ms > 3000:
            time.sleep(0.2)
        elif remaining_ms > 1000:
            time.sleep(0.05)
        else:
            # 最后 1 秒只用本地估算时间，不再请求服务器
            time.sleep(0.01)