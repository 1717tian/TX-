import requests
import json
import time
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed


# =================== 只需要改这里 ===================

# 秒杀日期
SECKILL_DATE = "2026-06-14"

# 秒杀时间：可改为 "10:00:00" 或 "15:00:00"
SECKILL_TIME = "15:00:00"

# 是否先检查库存
# False：到点后直接并发提交购买请求
# True：先 check-available，有库存再提交 do-goods
CHECK_STOCK_BEFORE_BUY = False

# 抢购地域顺序：4 上海，8 北京，1 广州
TARGET_REGION_IDS = [4, 8, 1]

# 并发数，建议和地域数量一致
MAX_WORKERS = 3

# 提前多少毫秒提交，默认 0 表示到点提交
# 例如想提前 100ms，则改成 100
BUY_OFFSET_MS = 0


# =================== 写死的活动参数 ===================

ACTIVITY_ID = 163657332947307
ACT_ID = 1843055693251603
GOODS_TYPE = "bundle_budget_mc_lg4_01"
BUSINESS_FROM = "lightningDeals"

# 不同场次对应的 business.id
# 你以后只改 SECKILL_DATE / SECKILL_TIME，程序会自动取这里的 business.id
BUSINESS_ID_MAP = {
    "2026-06-11 10:00:00": 23755,
    "2026-06-14 15:00:00": 23777,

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


# =================== 库存检测 ===================

def check_available():
    check_data = build_check_data()

    try:
        resp = session.post(
            CHECK_AVAILABLE_URL,
            json=check_data,
            headers=headers,
            timeout=10
        )

        print(f"库存检查接口返回：{resp.text}")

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
            timeout=10
        )

        print(f"🎯 核心购买接口返回 [{region_name} region_id={region_id}]：{resp.text}")

        resp.raise_for_status()
        return resp.json()

    except Exception as e:
        print(f"❌ 核心购买接口调用失败，region_id={region_id}，错误：{str(e)}")
        return None


def buy_now_concurrent(region_ids):
    workers = min(MAX_WORKERS, len(region_ids))

    with ThreadPoolExecutor(max_workers=workers) as executor:
        future_map = {
            executor.submit(buy_now, region_id): region_id
            for region_id in region_ids
        }

        for future in as_completed(future_map):
            region_id = future_map[future]
            region_name = REGION_MAP.get(region_id, f"未知地域 {region_id}")

            try:
                result = future.result()
            except Exception as e:
                print(f"❌ 地域 {region_name} region_id={region_id} 执行异常：{str(e)}")
                continue

            if isinstance(result, dict) and result.get("code") == 0:
                print(f"🎉 抢购成功！地域：{region_name}，region_id={region_id}")
                return result

            print(f"❌ 地域 {region_name} region_id={region_id} 抢购失败：{result}")

    return None


# =================== 时间处理 ===================

def get_server_time():
    """
    获取腾讯云服务器时间，返回毫秒时间戳。
    这里使用 UTC+8 北京时间做显示，但时间戳本身是标准 Unix 时间戳。
    """
    try:
        response = requests.head(
            ACTIVITY_URL,
            headers={
                "User-Agent": headers["User-Agent"],
                "referer": ACTIVITY_URL,
            },
            timeout=10,
            allow_redirects=True
        )
    except Exception as e:
        print(f"❌ 获取服务器时间失败：{str(e)}")
        return None

    server_time = response.headers.get("Date")

    if not server_time:
        print("❌ 未获取到服务器 Date 时间")
        return None

    try:
        utc_dt = datetime.strptime(
            server_time,
            "%a, %d %b %Y %H:%M:%S GMT"
        ).replace(tzinfo=timezone.utc)
    except ValueError:
        print(f"❌ 服务器时间格式解析失败：{server_time}")
        return None

    beijing_time = utc_dt.astimezone(CN_TZ)
    timestamp_ms = int(beijing_time.timestamp() * 1000)

    print(f"服务器时间 GMT：{utc_dt.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"北京时间：{beijing_time.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"时间戳毫秒：{timestamp_ms}")

    return timestamp_ms


def get_seckill_timestamp():
    seckill_dt = datetime.strptime(
        get_seckill_time_str(),
        "%Y-%m-%d %H:%M:%S"
    ).replace(tzinfo=CN_TZ)

    return int(seckill_dt.timestamp() * 1000)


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

    while True:
        current_time = get_server_time()

        if current_time is None:
            print("⚠️ 获取服务器时间失败，1 秒后重试")
            time.sleep(1)
            continue

        remaining_ms = seckill_timestamp - current_time
        remaining_seconds = remaining_ms / 1000

        if remaining_ms <= BUY_OFFSET_MS:
            print("秒杀开始！")

            if CHECK_STOCK_BEFORE_BUY:
                available_region_id = check_available()

                if available_region_id:
                    buy_now(available_region_id)
                else:
                    print("❌ 当前商品未开放、无库存或账号无购买资格，暂不提交购买请求")
            else:
                buy_now_concurrent(TARGET_REGION_IDS)

            break

        print(
            f"⏳ 当前服务器时间：{current_time}，"
            f"距离秒杀还有 {remaining_seconds:.3f} 秒"
        )

        if remaining_ms > 10000:
            time.sleep(3)
        elif remaining_ms > 3000:
            time.sleep(1)
        elif remaining_ms > 1000:
            time.sleep(0.2)
        else:
            time.sleep(0.05)