#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
ALI TWIST BOT - نسخة تيليجرام
==============================

نسخة تيليجرام من ALI TWIST LITE 1.4، بتعمل نفس الحاجات:

1) تسجيل دخول برقم الموبايل + كود التحقق (OTP)
2) عرض الرصيد
3) عرض الباقات
4) جمع النقاط من المهام غير المكتملة
5) استبدال باقة (سحب النقاط)

قواعد مهمة:
- مفيش أي بيانات بتتحفظ على القرص: لا أرقام، لا أكواد، لا جلسات، لا لوجات.
- الجلسة في الذاكرة بس، وأول ما السيرفر يعيد التشغيل بتحتاج تسجيل دخول جديد.
- البوت بيشتغل لصاحب واحد بس (OWNER_ID) وأي حد تاني بيترفض.

متغيرات البيئة:
    BOT_TOKEN          توكن البوت من BotFather (مطلوب)
    OWNER_ID           رقم تيليجرام بتاعك (مطلوب)
    PORT               بورت السيرفر الصحي (Render بيحدده لوحده)
    KEEPALIVE_MINUTES  كل كام دقيقة يبعت لنفسه طلب عشان ما ينامش (افتراضي 10)
    KEEPALIVE_URL      رابط الخدمة (بيتقري لوحده من RENDER_EXTERNAL_URL)
    MONTHLY_LIMIT      الحد الشهري المحلي للوحدات (افتراضي 2000)
    TWIST_BASE_URL     عنوان الـ API (افتراضي https://api.twistmena.com/music)

ملاحظة: واجهة Twist مافيهاش طلب سحب نقدي مستقل.
السحب في التطبيق نفسه هو استبدال باقة، والبوت بيستخدم نفس الطلب:
POST /loyalty/redeem/{package_id}
"""

import json
import os
import re
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

try:
    import requests
except ImportError:
    print("المكتبة الناقصة: requests")
    print("اتأكد إن requirements.txt فيه requests وإن الهوست ثبّتها.")
    raise SystemExit(1)


# ==========================================
# الإعدادات من متغيرات البيئة
# ==========================================

VERSION = "1.0"

BOT_TOKEN = (
    os.environ.get("BOT_TOKEN")
    or os.environ.get("TELEGRAM_BOT_TOKEN")
    or ""
).strip()

_OWNER_RAW = (
    os.environ.get("OWNER_ID")
    or os.environ.get("TELEGRAM_OWNER_ID")
    or ""
).strip()

OWNER_ID = int(_OWNER_RAW) if re.fullmatch(r"\d{1,20}", _OWNER_RAW) else None


def _int_env(name, default, low=None, high=None):
    raw = str(os.environ.get(name) or "").strip()
    if not re.fullmatch(r"\d{1,9}", raw):
        return default
    value = int(raw)
    if low is not None and value < low:
        return default
    if high is not None and value > high:
        return default
    return value


PORT = _int_env("PORT", 0, 1, 65535)
KEEPALIVE_MINUTES = _int_env("KEEPALIVE_MINUTES", 10, 3, 120)
MONTHLY_LIMIT = _int_env("MONTHLY_LIMIT", 2000, 1, 1000000)
KEEPALIVE_URL = (
    os.environ.get("KEEPALIVE_URL")
    or os.environ.get("RENDER_EXTERNAL_URL")
    or ""
).strip()

BASE_URL = (
    os.environ.get("TWIST_BASE_URL")
    or "https://api.twistmena.com/music"
).rstrip("/")

TIMEOUT = 25

HISTORY_PAGE_SIZE = 50

TG_API = "https://api.telegram.org/bot{token}/{method}"

MAX_MESSAGE = 3500


# ==========================================
# مفاتيح محتملة في ردود الخادم
# ==========================================

BALANCE_KEYS = (
    "balance",
    "availableBalance",
    "available_balance",
    "pointsBalance",
    "points_balance",
    "currentBalance",
    "current_balance",
    "balancePoints",
    "available",
    "coins",
    "coin",
    "points",
    "totalPoints",
    "total_points",
    "credit",
    "credits",
    "wallet",
    "score",
    "total",
    "amount",
    "value",
)

PACKAGE_LIST_KEYS = (
    "packages",
    "packageList",
    "package_list",
    "redeemPackages",
    "redeem_packages",
    "offers",
    "items",
    "data",
    "result",
    "results",
    "list",
    "rows",
    "records",
    "entries",
    "tiers",
    "plans",
    "products",
    "content",
    "payload",
    "response",
    "body",
)

PACKAGE_ID_KEYS = (
    "id",
    "package_id",
    "packageId",
    "packageID",
    "pkg_id",
    "pkgId",
    "productId",
    "product_id",
    "offerId",
    "offer_id",
    "code",
    "slug",
    "uuid",
    "_id",
    "key",
)

PACKAGE_COST_KEYS = (
    "cost",
    "points",
    "coins",
    "pointCost",
    "pointsCost",
    "costPoints",
    "pricePoints",
    "priceInPoints",
    "requiredPoints",
    "required_points",
    "price",
    "required",
    "needed",
    "totalPoints",
    "total",
)

PACKAGE_UNIT_KEYS = (
    "units",
    "unit",
    "unitAmount",
    "unitsCount",
    "unitCount",
    "amountUnits",
    "quantity",
    "qty",
    "volume",
    "size",
    "sizeInGB",
    "gb",
    "bandwidth",
    "data",
    "amount",
    "value",
)

PACKAGE_NAME_KEYS = (
    "name",
    "title",
    "description",
    "label",
    "packageName",
    "package_name",
    "displayName",
    "display_name",
    "caption",
    "text",
)


# ==========================================
# أدوات مساعدة
# ==========================================

def now():
    return datetime.now().astimezone()


def today():
    return now().strftime("%Y-%m-%d")


def mask_phone(phone):
    phone = str(phone or "")
    if len(phone) < 7:
        return "*******"
    if phone.startswith("20"):
        phone = "0" + phone[2:]
    return phone[:3] + "*****" + phone[-3:]


def format_phone(phone):
    phone = str(phone or "").translate(DIGITS_MAP)
    phone = re.sub(r"[\s()+\-]", "", phone)
    if phone.startswith("0"):
        phone = "20" + phone[1:]
    elif not phone.startswith("20"):
        phone = "20" + phone
    if not re.fullmatch(r"201[0125][0-9]{8}", phone):
        raise ValueError("رقم الهاتف المصري غير صحيح.")
    return phone


def safe_text(value):
    text = str(value)
    return re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", text)[:180]


def to_int(value, default=None):
    try:
        if isinstance(value, bool):
            return default
        text = str(value).strip().replace(",", "")
        if not re.fullmatch(r"-?\d+(?:\.0+)?", text):
            return default
        return int(text.split(".")[0])
    except (ValueError, TypeError):
        return default


DIGITS_MAP = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹",
    "01234567890123456789",
)


def to_number(value, default=None):
    """رقم من int أو float أو نص، ويتحمّل الفواصل والأرقام العربية."""
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)

    text = str(value).translate(DIGITS_MAP)
    text = re.sub(r"[\s\u00a0\u202f,\u066c']", "", text)

    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if re.fullmatch(r"-?\d+\.\d+", text):
        return int(float(text))

    match = re.search(r"-?\d+", text)
    if match:
        return int(match.group(0))

    return default


def clip_text(value, limit=300):
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", str(value))
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[:limit] + " ..."
    return text


def number_from(value, depth=0):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, dict):
        if depth > 3:
            return None
        for key in BALANCE_KEYS:
            if key in value:
                found = number_from(value[key], depth + 1)
                if found is not None:
                    return found
        return None
    if isinstance(value, list):
        return None
    return to_number(value)


def balance_from_text(value):
    if not value:
        return None
    text = str(value).strip()
    if re.fullmatch(r"-?\d+", text):
        return to_number(text)

    pattern = r'"?(' + "|".join(BALANCE_KEYS) + r')"?\s*[:=]\s*"?(-?\d[\d,]*)'
    match = re.search(pattern, text, re.IGNORECASE)
    if not match:
        return None
    return to_number(match.group(2))


def find_balance(payload, depth=0):
    if payload is None or depth > 4:
        return None

    if isinstance(payload, str):
        text = payload.strip()
        if text[:1] in ("[", "{"):
            try:
                return find_balance(json.loads(text), depth + 1)
            except ValueError:
                return None
        return balance_from_text(text)

    if isinstance(payload, list):
        for item in payload[:10]:
            found = find_balance(item, depth + 1)
            if found is not None:
                return found
        return None

    if not isinstance(payload, dict):
        return None

    for key in BALANCE_KEYS:
        if key in payload:
            found = number_from(payload[key], depth + 1)
            if found is not None:
                return found

    for value in payload.values():
        if isinstance(value, dict):
            found = find_balance(value, depth + 1)
            if found is not None:
                return found

    return None


def find_list(payload, keys, depth=0):
    """أول قائمة عناصر في الرد، بأي شكل."""
    if payload is None or depth > 5:
        return None

    if isinstance(payload, str):
        text = payload.strip()
        if text[:1] in ("[", "{"):
            try:
                return find_list(json.loads(text), keys, depth + 1)
            except ValueError:
                return None
        return None

    if isinstance(payload, list):
        return payload

    if not isinstance(payload, dict):
        return None

    for key in keys:
        if key in payload:
            found = find_list(payload[key], keys, depth + 1)
            if found is not None:
                return found

    for value in payload.values():
        if isinstance(value, list):
            return value

    for value in payload.values():
        if isinstance(value, dict):
            found = find_list(value, keys, depth + 1)
            if found is not None:
                return found

    values = []
    for key, value in payload.items():
        if not isinstance(value, dict):
            continue
        item = dict(value)
        if pick_id(item) is None and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", str(key)):
            item["id"] = str(key)
        values.append(item)

    if values and len(values) == len(payload):
        return values

    return None


def pick_number(item, keys):
    if not isinstance(item, dict):
        return None

    for key in keys:
        if key not in item:
            continue

        value = item[key]

        if isinstance(value, dict):
            found = pick_number(value, keys)
            if found is None:
                found = pick_number(value, BALANCE_KEYS)
            if found is not None:
                return found
            continue

        if isinstance(value, list):
            continue

        found = to_number(value)
        if found is not None:
            return found

    return None


def pick_text(item, keys, default=None):
    if not isinstance(item, dict):
        return default

    for key in keys:
        if key not in item:
            continue

        value = item[key]

        if isinstance(value, dict):
            for inner in value.values():
                if isinstance(inner, str) and inner.strip():
                    return safe_text(inner)
            continue

        if isinstance(value, (list, tuple)):
            for inner in value:
                if isinstance(inner, str) and inner.strip():
                    return safe_text(inner)
            continue

        if value is None:
            continue

        text = safe_text(value)
        if text.strip():
            return text

    return default


def pick_id(item):
    if not isinstance(item, dict):
        return None

    for key in PACKAGE_ID_KEYS:
        value = item.get(key)
        if value is None or isinstance(value, (dict, list)):
            continue
        text = str(value).strip()
        if re.fullmatch(r"[A-Za-z0-9_-]{1,100}", text):
            return text

    for key, value in item.items():
        if "id" not in str(key).lower():
            continue
        if value is None or isinstance(value, (dict, list)):
            continue
        text = str(value).strip()
        if re.fullmatch(r"[A-Za-z0-9_-]{1,100}", text):
            return text

    return None


def classify_numbers(item):
    """يستنتج السعر والوحدات من أسماء المفاتيح نفسها."""
    cost = None
    units = None

    for key, value in item.items():
        if isinstance(value, (dict, list)):
            continue

        number = to_number(value)
        if number is None or number < 0:
            continue

        name = str(key).lower()

        if cost is None and any(
            token in name
            for token in ("cost", "price", "point", "coin", "required", "need")
        ):
            cost = number
            continue

        if units is None and any(
            token in name
            for token in (
                "unit",
                "amount",
                "quantity",
                "qty",
                "size",
                "gb",
                "volume",
                "data",
                "bandwidth",
            )
        ):
            units = number

    return cost, units


def unwrap_package(item):
    if not isinstance(item, dict):
        return {}

    has_number = any(
        not isinstance(value, (dict, list)) and to_number(value) is not None
        for value in item.values()
    )
    if has_number:
        return item

    inner = [(key, value) for key, value in item.items() if isinstance(value, dict)]
    if len(inner) == 1:
        merged = dict(item)
        merged.pop(inner[0][0])
        merged.update(inner[0][1])
        return merged

    return item


def build_packages(items):
    packages = []
    seen = set()

    if isinstance(items, dict):
        items = [items]

    if not isinstance(items, list):
        return packages

    for item in items:
        if not isinstance(item, dict):
            continue

        item = unwrap_package(item)

        package_id = pick_id(item)
        cost = pick_number(item, PACKAGE_COST_KEYS)
        units = pick_number(item, PACKAGE_UNIT_KEYS)
        extra_cost, extra_units = classify_numbers(item)

        if cost is None:
            cost = extra_cost
        if units is None:
            units = extra_units

        if package_id is None or cost is None:
            continue
        if cost <= 0:
            continue
        if units is None or units < 0:
            units = 0
        if package_id in seen:
            continue

        seen.add(package_id)

        name = pick_text(item, PACKAGE_NAME_KEYS, f"باقة {package_id}")

        packages.append(
            {
                "id": package_id,
                "name": name,
                "units": int(units),
                "cost": int(cost),
            }
        )

    return packages


def units_text(package):
    units = to_number((package or {}).get("units"), 0)
    if units is None:
        units = 0
    if units > 0:
        return f"{units} وحدة"
    return "وحدات غير محددة"


def first(data, keys, default=None):
    if not isinstance(data, dict):
        return default
    for key in keys:
        value = data.get(key)
        if value is not None:
            return value
    return default


def unwrap(data):
    if isinstance(data, dict):
        inner = data.get("data")
        if isinstance(inner, dict):
            return inner
    return data


def parse_date(value):
    if value is None:
        return None
    try:
        if isinstance(value, (int, float)):
            stamp = float(value)
            if stamp > 10 ** 12:
                stamp /= 1000
            return datetime.fromtimestamp(stamp).astimezone()

        raw = str(value).strip()
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone()
    except (ValueError, OSError, OverflowError, TypeError):
        return None


def money(value):
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return str(value)


# ==========================================
# أخطاء الـ API
# ==========================================

class APIError(Exception):
    pass


class SessionExpired(APIError):
    pass


class UncertainResult(APIError):
    pass


# ==========================================
# Twist API
# ==========================================

class TwistAPI:

    def __init__(self, account=None):
        self.session = requests.Session()
        self.account = dict(account or {})
        self.phone = self.account.get("phone")
        self.device_id = self.account.get("device_id", "AP3A.240905.015.A2")
        self.tg_device_id = self.account.get("tg_device_id") or str(uuid.uuid4())
        self.session_id = self.account.get("session_id") or str(uuid.uuid4())
        self.last_status = None
        self.last_raw = ""
        self.diagnostic = ""

    def close(self):
        try:
            self.session.close()
        except Exception:
            pass

    def headers(self):
        headers = {
            "user-agent": "Twist-Mobile/11.2.9 (Android; 15; Mobile; music; ar-EG)",
            "app_version": "11.2.9",
            "appversion": "11.2.9",
            "channel": "mobileapp",
            "platform": "android",
            "accept": "application/json",
            "accept-language": "ar",
            "content-type": "application/json",
            "device_id": self.device_id,
            "tgdeviceid": self.tg_device_id,
            "sessionid": self.session_id,
        }

        token = self.account.get("token")
        access = self.account.get("access_token")
        tg_token = self.account.get("tg_token")
        refresh = self.account.get("refresh_token")

        if token:
            headers["Authorization"] = f"Bearer {token}"
        if access:
            headers["access-token"] = access
        if tg_token:
            headers["tg-token"] = tg_token
        if refresh:
            headers["tg-refresh-token"] = refresh

        return headers

    def request(self, method, path, **kwargs):
        if not path.startswith("/") or "://" in path:
            raise APIError("مسار الطلب غير صالح.")

        url = BASE_URL + path
        method = method.upper()
        attempts = 3 if method == "GET" else 1

        for attempt in range(attempts):
            try:
                response = self.session.request(
                    method,
                    url,
                    headers=self.headers(),
                    timeout=TIMEOUT,
                    allow_redirects=False,
                    **kwargs,
                )
            except requests.exceptions.SSLError:
                raise APIError("تعذر التحقق من شهادة الاتصال الآمن.")
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
                if attempt + 1 < attempts:
                    time.sleep(2 ** attempt)
                    continue
                if method == "POST":
                    raise UncertainResult(
                        "انقطع الاتصال أثناء إرسال الطلب. تحقق من النتيجة قبل تكراره."
                    )
                raise APIError("تعذر الاتصال بالخادم.")
            except requests.RequestException:
                raise APIError("حدث خطأ في الاتصال.")

            status = response.status_code
            self.last_status = status

            try:
                self.last_raw = response.text or ""
            except (ValueError, UnicodeDecodeError, LookupError):
                self.last_raw = ""

            if status == 401:
                raise SessionExpired("الجلسة غير صالحة أو انتهت.")
            if status == 403:
                raise APIError("رفض الخادم العملية (HTTP 403).")
            if status == 429:
                raise APIError("عدد الطلبات كبير. استنى شوية وجرب تاني.")
            if status in (500, 502, 503, 504):
                if attempt + 1 < attempts:
                    time.sleep(2 ** attempt)
                    continue
                if method == "POST":
                    raise UncertainResult("تعذر تأكيد نتيجة العملية من الخادم.")
                raise APIError(f"مشكلة مؤقتة بالخادم (HTTP {status}).")
            if not 200 <= status < 300:
                raise APIError(f"فشل الطلب (HTTP {status}).")

            if not response.content:
                return {}

            try:
                data = response.json()
            except ValueError:
                raise APIError("رد الخادم غير قابل للقراءة.")

            if isinstance(data, dict):
                if data.get("success") is False or data.get("ok") is False:
                    raise APIError("رفض الخادم تنفيذ العملية.")

            return data

        raise APIError("تعذر إكمال الطلب.")

    # --------------------------------------
    # تسجيل الدخول
    # --------------------------------------

    def _describe_login_failure(self, method, path, status, payload):
        """سطر تشخيص قصير ومخفي البيانات، للمساعدة لو الدخول اترفض."""
        try:
            keys = ", ".join(str(k) for k in (payload or {}).keys())[:120]
            body = self.last_raw or ""
            try:
                parsed = json.loads(body)
                sensitive = re.compile(
                    r"token|access|refresh|session|auth|jwt|ticket|verifycode|code",
                    re.IGNORECASE,
                )

                def redact(value):
                    if isinstance(value, dict):
                        return {
                            k: ("<redacted>" if sensitive.search(str(k)) else redact(v))
                            for k, v in value.items()
                        }
                    if isinstance(value, list):
                        return [redact(v) for v in value]
                    return value

                body = json.dumps(redact(parsed), ensure_ascii=False, default=str)
            except (TypeError, ValueError):
                body = re.sub(r"[A-Za-z0-9]{20,}", "<redacted>", str(body))

            body = re.sub(r"\d{4,}", "####", body)
            body = clip_text(body, 220)
            return (
                f"\n\n🔧 تشخيص: HTTP {status} | {method} {path}"
                f"\nالمفاتيح: {keys or '-'}"
                f"\nالرد: {body or '-'}"
            )
        except Exception:
            return f"\n\n🔧 تشخيص: HTTP {status} | {method} {path}"

    def send_otp(self, phone):
        self.phone = format_phone(phone)
        payload = {"dial": self.phone}
        try:
            return self.request("POST", "/Dlogin/sendCode", json=payload)
        except (APIError, UncertainResult) as exc:
            if isinstance(exc, SessionExpired):
                raise
            raise APIError(
                str(exc)
                + self._describe_login_failure("POST", "/Dlogin/sendCode", self.last_status, payload)
            )

    def verify_otp(self, code):
        if not re.fullmatch(r"[0-9]{4,8}", code):
            raise APIError("تنسيق رمز التحقق غير صحيح.")

        payload = {
            "dial": self.phone,
            "verifyCode": code,
            "socialServiceName": "",
            "socialServiceToken": "",
        }

        try:
            response = self.request("POST", "/Dlogin/verify", json=payload)
        except (APIError, UncertainResult) as exc:
            if isinstance(exc, SessionExpired):
                raise
            raise APIError(
                str(exc)
                + self._describe_login_failure("POST", "/Dlogin/verify", self.last_status, payload)
            )

        data = unwrap(response)
        if not isinstance(data, dict):
            raise APIError("تعذر قراءة بيانات تسجيل الدخول.")

        record = {
            "phone": self.phone,
            "device_id": self.device_id,
            "tg_device_id": self.tg_device_id,
            "session_id": self.session_id,
            "token": first(data, ["token", "access_token"]),
            "access_token": data.get("accessToken"),
            "tg_token": data.get("tgToken"),
            "refresh_token": data.get("refreshToken"),
        }

        if not any([record["token"], record["access_token"], record["tg_token"]]):
            raise APIError("لم يتم استلام جلسة تسجيل دخول صالحة.")

        self.account = record
        return record

    # --------------------------------------
    # قراءات
    # --------------------------------------

    def fetch_tolerant(self, path):
        """GET يرجّع (data, error) بدون ما يوقف التشغيل."""
        try:
            return self.request("GET", path), None
        except SessionExpired:
            raise
        except APIError as exc:
            return None, str(exc)

    def get_balance(self):
        data, error = self.fetch_tolerant("/user/loyalty/balance/details")

        balance = find_balance(data)
        if balance is None:
            balance = balance_from_text(self.last_raw)
        if balance is not None:
            return balance

        raise APIError(error or "تعذر تحديد الرصيد من رد الخادم.")

    def get_tasks(self):
        response = self.request("GET", "/user/loyalty/achievements/v2")
        data = unwrap(response)

        if not isinstance(data, dict):
            raise APIError("تنسيق المهام غير معروف.")

        categories = data.get("badges")
        if not isinstance(categories, list):
            raise APIError("لم يتم العثور على قائمة المهام.")

        tasks = []
        for category in categories:
            if not isinstance(category, dict):
                continue
            entries = category.get("badges", [])
            if not isinstance(entries, list):
                continue
            for task in entries:
                if isinstance(task, dict):
                    tasks.append(task)

        return tasks

    def collect_tasks(self):
        result = {
            "ok": False,
            "earned": 0,
            "success": 0,
            "failed": 0,
            "skipped": 0,
            "items": [],
            "error": None,
        }

        try:
            tasks = self.get_tasks()
        except SessionExpired:
            raise
        except APIError as exc:
            result["error"] = str(exc)
            return result

        if not tasks:
            result["ok"] = True
            result["error"] = "الخادم مش راجع أي مهام."
            return result

        for index, task in enumerate(tasks, 1):
            if not isinstance(task, dict):
                continue

            title = safe_text(
                first(task, ["title", "name", "description"], f"مهمة {index}")
            )
            reward = task_points(task)

            item = {
                "id": None,
                "title": title,
                "points": reward,
                "status": "failed",
                "error": None,
            }

            if task_complete(task):
                item["status"] = "skipped"
                item["error"] = "مكتملة أو اتحصلت قبل كده."
                result["skipped"] += 1
                result["items"].append(item)
                continue

            task_id = first(task, ["id", "actionId", "achievementId", "taskId"])
            if task_id is None or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", str(task_id)):
                item["error"] = "مفيش معرّف صالح للمهمة."
                result["failed"] += 1
                result["items"].append(item)
                continue

            item["id"] = str(task_id)

            try:
                self.request("POST", f"/loyalty/action/{item['id']}")
            except SessionExpired:
                raise
            except APIError as exc:
                item["error"] = str(exc)
                result["failed"] += 1
                result["items"].append(item)
                time.sleep(0.25)
                continue

            item["status"] = "success"
            result["success"] += 1
            result["earned"] += reward
            result["items"].append(item)
            time.sleep(0.25)

        result["ok"] = True
        return result

    def get_packages(self):
        data, error = self.fetch_tolerant("/user/loyalty/packages")

        items = find_list(data, PACKAGE_LIST_KEYS)
        if items is None and isinstance(data, dict):
            items = [data]

        packages = build_packages(items)
        if packages:
            return sorted(packages, key=lambda p: (p["units"], p["cost"]))

        if isinstance(items, list) and not items:
            return []

        raise APIError(error or "تنسيق الباقات غير معروف.")

    def get_history(self):
        history = []
        seen_pages = set()

        for page in range(1, 21):
            data = self.request(
                "GET",
                "/user/loyalty/history",
                params={"page": page, "limit": HISTORY_PAGE_SIZE},
            )

            if isinstance(data, list):
                entries = data
            else:
                entries = first(
                    data, ["data", "history", "transactions", "items", "content"]
                )
                if isinstance(entries, dict):
                    entries = first(entries, ["items", "content", "data"])

            if not isinstance(entries, list):
                raise APIError("تنسيق سجل العمليات غير معروف.")

            if not entries:
                return history

            signature = json.dumps(entries, sort_keys=True, ensure_ascii=False)
            if signature in seen_pages:
                raise APIError("الخادم رجع صفحة مكررة من السجل.")
            seen_pages.add(signature)

            history.extend(item for item in entries if isinstance(item, dict))

            if len(entries) < HISTORY_PAGE_SIZE:
                return history

        raise APIError("سجل العمليات أكبر من حد القراءة.")

    def redeem(self, package_id):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", str(package_id)):
            raise APIError("معرّف الباقة غير صحيح.")

        result = self.request("POST", f"/loyalty/redeem/{package_id}")

        if isinstance(result, dict):
            if result.get("success") is True:
                return True
            status = str(result.get("status", "")).lower()
            if status in ("success", "succeeded", "completed"):
                return True

        raise UncertainResult(
            "الطلب اتبعت، بس الخادم ما أكدش نجاحه. "
            "راجع رصيدك وسجل العمليات قبل أي محاولة تانية."
        )


def task_complete(task):
    value = first(task, ["rewarded", "completed", "isCompleted"], False)
    return value is True or str(value).lower() in ("1", "true", "completed")


def task_points(task):
    reward = task.get("reward")
    if isinstance(reward, dict):
        amount = first(reward, ["points", "coins", "amount"])
        if amount is not None:
            return to_int(amount, 0)
    return to_int(first(task, ["coins", "points", "rewardPoints"]), 0)


def monthly_used(api):
    """الوحدات المسحوبة هذا الشهر من سجل العمليات، وعدد البنود غير المؤكدة."""
    history = api.get_history()
    current = now()

    used = 0
    uncertain = 0

    for item in history:
        kind = str(
            first(item, ["type", "transactionType", "operation", "action"], "")
        ).lower()
        description = str(
            first(item, ["description", "title", "name", "details"], "")
        )

        is_redeem = (
            "redeem" in kind
            or "withdraw" in kind
            or "استبدال" in description
            or "سحب" in description
        )
        if not is_redeem:
            continue

        status = str(item.get("status", "")).lower()
        if status in ("failed", "cancelled", "rejected"):
            continue

        date = parse_date(
            first(item, ["createdAt", "created_at", "date", "timestamp", "transactionDate"])
        )

        if date is None:
            uncertain += 1
            continue

        if (date.year, date.month) != (current.year, current.month):
            continue

        if status not in ("success", "succeeded", "completed", "approved", "1"):
            uncertain += 1
            continue

        units = to_int(first(item, ["units", "unitAmount"]))
        if not units:
            match = re.search(
                r"(\d+)\s*(?:وحدة|وحده|وحدات|units?)", description, re.IGNORECASE
            )
            if match:
                units = int(match.group(1))

        if units is None or units <= 0:
            uncertain += 1
            continue

        used += units

    return used, uncertain


# ==========================================
# تيليجرام
# ==========================================

class TgError(Exception):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def tg(method, http_timeout=30, **params):
    url = TG_API.format(token=BOT_TOKEN, method=method)
    try:
        response = requests.post(url, json=params, timeout=http_timeout)
    except requests.exceptions.RequestException as exc:
        raise TgError(f"تعذر الاتصال بتليجرام ({type(exc).__name__})") from None

    try:
        data = response.json()
    except ValueError:
        raise TgError(f"رد غير مفهوم من تليجرام (HTTP {response.status_code})") from None

    if not data.get("ok"):
        raise TgError(
            str(data.get("description") or "خطأ غير معروف")[:200],
            data.get("error_code"),
        )

    return data.get("result")


MAIN_KEYBOARD = {
    "keyboard": [
        [{"text": "💰 الرصيد"}, {"text": "📦 الباقات"}],
        [{"text": "🎯 اجمع"}, {"text": "💳 استبدل"}],
        [{"text": "🚪 خروج"}],
    ],
    "resize_keyboard": True,
    "is_persistent": True,
}


def send(chat_id, text, markup=None):
    """بيبعت رسالة، ولو طويلة بيقسمها."""
    text = str(text)
    chunks = []

    while text:
        if len(text) <= MAX_MESSAGE:
            chunks.append(text)
            break
        cut = text.rfind("\n", 0, MAX_MESSAGE)
        if cut < 200:
            cut = MAX_MESSAGE
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")

    for index, chunk in enumerate(chunks):
        params = {"chat_id": chat_id, "text": chunk}
        if markup is not None and index == len(chunks) - 1:
            params["reply_markup"] = markup
        try:
            tg("sendMessage", **params)
        except TgError as exc:
            print(f"sendMessage failed: {exc}")


def delete_message(chat_id, message_id):
    try:
        tg("deleteMessage", chat_id=chat_id, message_id=message_id)
    except TgError:
        pass


def answer_callback(callback_id, text=None, alert=False):
    params = {"callback_query_id": callback_id}
    if text:
        params["text"] = text
        params["show_alert"] = alert
    try:
        tg("answerCallbackQuery", **params)
    except TgError:
        pass


# ==========================================
# حالة الجلسة (في الذاكرة فقط)
# ==========================================

class Session:
    def __init__(self):
        self.api = None
        self.phone = None
        self.stage = None          # None | "phone" | "otp"
        self.pending_phone = None
        self.otp_attempts = 0
        self.packages = []
        self.packages_at = 0.0
        self.last_redeem_date = None
        self.last_seen = time.time()

    def reset_login(self):
        if self.api is not None:
            self.api.close()
        self.api = None
        self.phone = None
        self.stage = None
        self.pending_phone = None
        self.otp_attempts = 0
        self.packages = []
        self.packages_at = 0.0


SESSIONS = {}


def session_for(chat_id):
    session = SESSIONS.get(chat_id)
    if session is None:
        session = Session()
        SESSIONS[chat_id] = session
    session.last_seen = time.time()
    return session


def allowed(user_id):
    """البوت لصاحب واحد بس."""
    if OWNER_ID is None:
        return True  # وضع الإعداد: بنقول له رقمه وبنسكّت الباقي
    return int(user_id) == OWNER_ID


# ==========================================
# الأزرار والمنيو
# ==========================================

HELP_TEXT = (
    "📋 الأزرار:\n"
    "💰 الرصيد - يشوف نقاطك\n"
    "📦 الباقات - الباقات المتاحة\n"
    "🎯 اجمع - يجمع نقاط المهام الناقصة\n"
    "💳 استبدل - يستبدل باقة (سحب)\n"
    "🚪 خروج - يقفل الجلسة\n\n"
    "🔐 الأمان: مفيش أي بيانات بتتحفظ. "
    "الجلسة في الذاكرة بس، ولو السيرفر عمل ريستارت هتسجل دخول تاني."
)


def menu_text(session):
    if session.api is None:
        status = "🔴 مش مسجل دخول"
    else:
        status = f"🟢 داخل بحساب {mask_phone(session.phone)}"
    return (
        f"مرحبا 👋\n{status}\n\n"
        "اختار من الأزرار تحت، أو اكتب /help."
    )


def require_login(chat_id, session):
    if session.api is not None:
        return True
    session.reset_login()
    session.stage = "phone"
    send(
        chat_id,
        "🔐 محتاج تسجيل دخول الأول.\n\n"
        "ابعت رقم الموبايل اللي على حساب Twist\n"
        "مثال: 01012345678\n\n"
        "(الرقم مش بيتحفظ، وبينتهي مع الجلسة.)",
        markup={"remove_keyboard": True},
    )
    return False


# ==========================================
# العمليات
# ==========================================

def op_balance(chat_id, session):
    try:
        balance = session.api.get_balance()
    except SessionExpired:
        raise
    except APIError as exc:
        send(chat_id, f"❌ تعذر قراءة الرصيد.\n{exc}")
        return

    text = f"💰 الرصيد الحالي\n\n{money(balance)} نقطة"

    try:
        used, uncertain = monthly_used(session.api)
        if uncertain:
            text += f"\n\n⚠️ المسحوب هذا الشهر مش مؤكد ({uncertain} بند مش واضح في السجل)."
        else:
            remaining = max(0, MONTHLY_LIMIT - used)
            text += (
                f"\n\nالمسحوب هذا الشهر: {used} وحدة"
                f"\nالمتبقي من الحد: {remaining} وحدة"
            )
    except SessionExpired:
        raise
    except APIError:
        text += "\n\n(تعذر قراءة سجل الشهر، الرصيد فوق صحيح.)"

    send(chat_id, text, markup=MAIN_KEYBOARD)


def op_packages(chat_id, session):
    try:
        balance = session.api.get_balance()
    except SessionExpired:
        raise
    except APIError:
        balance = None

    try:
        packages = session.api.get_packages()
    except SessionExpired:
        raise
    except APIError as exc:
        send(chat_id, f"❌ تعذر قراءة الباقات.\n{exc}")
        return

    session.packages = packages
    session.packages_at = time.time()

    if not packages:
        send(chat_id, "الخادم مش راجع أي باقات دلوقتي.")
        return

    lines = ["📦 الباقات المتاحة"]
    if balance is not None:
        lines.append(f"رصيدك: {money(balance)} نقطة")
    lines.append("")

    for package in packages[:40]:
        if balance is not None and package["cost"] <= balance:
            mark = "✅"
        elif balance is not None:
            mark = "❌"
        else:
            mark = "•"
        lines.append(
            f"{mark} {package['name']}\n"
            f"   {units_text(package)} — {money(package['cost'])} نقطة"
        )

    if len(packages) > 40:
        lines.append(f"\n(وفي {len(packages) - 40} باقة تانية)")

    if balance is not None:
        lines.append("\n✅ = يناسب رصيدك | ❌ = أعلى من رصيدك")

    send(chat_id, "\n".join(lines), markup=MAIN_KEYBOARD)


def op_collect(chat_id, session):
    api = session.api

    before = None
    try:
        before = api.get_balance()
    except SessionExpired:
        raise
    except APIError:
        before = None

    send(chat_id, "⏳ بجمع النقاط...")

    result = api.collect_tasks()

    if not result.get("ok"):
        send(chat_id, "❌ الجمع ما تمش.\n" + str(result.get("error") or "سبب غير معروف"))
        return

    after = None
    for _attempt in range(3):
        try:
            after = api.get_balance()
        except SessionExpired:
            raise
        except APIError:
            after = None
            break

        if (
            after is None
            or before is None
            or after != before
            or result.get("earned", 0) <= 0
        ):
            break
        time.sleep(2)

    lines = ["🎯 نتيجة الجمع", ""]
    lines.append(f"✅ نجحت: {result['success']} مهمة")
    if result["failed"]:
        lines.append(f"❌ فشلت: {result['failed']} مهمة")
    lines.append(f"⏭️ مكتملة قبل كده: {result['skipped']} مهمة")
    lines.append(f"➕ نقاط جديدة: {money(result['earned'])}")

    if before is not None:
        lines.append("")
        lines.append(f"الرصيد قبل: {money(before)}")
    if after is not None:
        lines.append(f"الرصيد بعد: {money(after)}")

    failures = [item for item in result["items"] if item["status"] == "failed"]
    if failures:
        lines.append("")
        lines.append("مهام ما تمتش:")
        for item in failures[:5]:
            lines.append(f"• {item['title']}: {item['error'] or 'سبب غير معروف'}")

    if not result["success"] and not failures:
        lines.append("")
        lines.append("مفيش مهام ناقصة تتحصل دلوقتي.")

    send(chat_id, "\n".join(lines), markup=MAIN_KEYBOARD)


def op_redeem_start(chat_id, session):
    api = session.api

    if session.last_redeem_date == today():
        send(
            chat_id,
            "⚠️ في محاولة استبدال متسجلة النهاردة.\n"
            "راجع التطبيق الرسمي قبل أي عملية تانية.",
            markup=MAIN_KEYBOARD,
        )
        return

    try:
        balance = api.get_balance()
    except SessionExpired:
        raise
    except APIError as exc:
        send(chat_id, f"❌ تعذر قراءة الرصيد.\n{exc}")
        return

    try:
        packages = api.get_packages()
    except SessionExpired:
        raise
    except APIError as exc:
        send(chat_id, f"❌ تعذر قراءة الباقات.\n{exc}")
        return

    try:
        used, uncertain = monthly_used(api)
    except SessionExpired:
        raise
    except APIError:
        used, uncertain = None, 1

    if used is None or uncertain:
        send(
            chat_id,
            "⚠️ تعذر تأكيد المسحوب هذا الشهر من سجل العمليات.\n"
            "الاستبدال مش هيتنفذ غير لما السجل يتأكد. جرب بعد شوية.",
            markup=MAIN_KEYBOARD,
        )
        return

    remaining = max(0, MONTHLY_LIMIT - used)
    affordable = [p for p in packages if p["cost"] <= balance]

    header = (
        f"💳 الاستبدال\n\n"
        f"رصيدك: {money(balance)} نقطة\n"
        f"المسحوب هذا الشهر: {used} وحدة\n"
        f"المتبقي من الحد: {remaining} وحدة\n"
    )

    if not packages:
        send(chat_id, header + "\nالخادم مش راجع أي باقات.", markup=MAIN_KEYBOARD)
        return

    if not affordable:
        cheapest = min(packages, key=lambda p: p["cost"])
        send(
            chat_id,
            header
            + "\n❌ مفيش باقة تناسب رصيدك حالياً.\n\n"
            + f"أرخص باقة: {cheapest['name']} — {money(cheapest['cost'])} نقطة",
            markup=MAIN_KEYBOARD,
        )
        return

    session.packages = affordable
    session.packages_at = time.time()

    rows = []
    for index, package in enumerate(affordable[:12]):
        label = f"{units_text(package)} • {money(package['cost'])} نقطة"
        if package["units"] > remaining:
            label = "⚠️ " + label
        rows.append([{"text": label, "callback_data": f"p:{index}"}])
    rows.append([{"text": "❌ إلغاء", "callback_data": "c"}])

    send(
        chat_id,
        header + "\nاختار الباقة اللي عايز تستبدلها:",
        markup={"inline_keyboard": rows},
    )


def op_redeem_confirm(chat_id, session, index):
    if session.api is None:
        send(chat_id, "الجلسة قفلت، ابعت الرقم تاني.")
        return

    if index < 0 or index >= len(session.packages):
        send(chat_id, "الباقات اتغيرت. اضغط استبدل من جديد.", markup=MAIN_KEYBOARD)
        return

    package = session.packages[index]

    try:
        balance = session.api.get_balance()
    except SessionExpired:
        raise
    except APIError as exc:
        send(chat_id, f"❌ تعذر قراءة الرصيد.\n{exc}")
        return

    text = (
        "🧾 مراجعة الاستبدال\n\n"
        f"الباقة: {package['name']}\n"
        f"الوحدات: {units_text(package)}\n"
        f"التكلفة: {money(package['cost'])} نقطة\n"
        f"رصيدك الحالي: {money(balance)} نقطة\n"
        f"الحساب: {mask_phone(session.phone)}\n\n"
        "لو أكدت، النقاط هتتخصم من حسابك ومش هينفع التراجع."
    )

    send(
        chat_id,
        text,
        markup={
            "inline_keyboard": [
                [{"text": "✅ أيوه، استبدل", "callback_data": f"ok:{index}"}],
                [{"text": "❌ إلغاء", "callback_data": "c"}],
            ]
        },
    )


def op_redeem_execute(chat_id, session, index):
    api = session.api

    if api is None:
        send(chat_id, "الجلسة قفلت، ابعت الرقم تاني.")
        return

    if index < 0 or index >= len(session.packages):
        send(chat_id, "الباقات اتغيرت. اضغط استبدل من جديد.", markup=MAIN_KEYBOARD)
        return

    selected = session.packages[index]

    if session.last_redeem_date == today():
        send(
            chat_id,
            "⚠️ في محاولة استبدال متسجلة النهاردة. راجع التطبيق الرسمي.",
            markup=MAIN_KEYBOARD,
        )
        return

    send(chat_id, "⏳ بستبدل...")

    try:
        current_balance = api.get_balance()
        current_packages = api.get_packages()

        matching = [
            pkg
            for pkg in current_packages
            if pkg["id"] == selected["id"]
            and pkg["units"] == selected["units"]
            and pkg["cost"] == selected["cost"]
        ]

        if len(matching) != 1:
            raise APIError("بيانات الباقة اتغيرت. اضغط استبدل واختار من جديد.")

        if current_balance < selected["cost"]:
            raise APIError("الرصيد الحالي مش كافي.")

        used_now, uncertain_now = monthly_used(api)
        if uncertain_now:
            raise APIError("سجل السحب مش مؤكد. راجع التطبيق الرسمي.")

        if used_now + selected["units"] > MONTHLY_LIMIT:
            raise APIError("الباقة دي تتجاوز الحد الشهري المحلي.")

        session.last_redeem_date = today()

        api.redeem(selected["id"])

    except SessionExpired:
        raise
    except UncertainResult as exc:
        send(
            chat_id,
            "⚠️ الطلب اتبعت بس الخادم ما أكدش النتيجة.\n\n"
            f"{exc}\n\n"
            "افتح التطبيق الرسمي وشوف الرصيد والسجل قبل أي محاولة تانية.",
            markup=MAIN_KEYBOARD,
        )
        return
    except APIError as exc:
        session.last_redeem_date = None
        send(chat_id, f"❌ الاستبدال ما تمش.\n{exc}", markup=MAIN_KEYBOARD)
        return

    send(chat_id, "✅ الخادم أكد الاستبدال.")

    try:
        new_balance = api.get_balance()
    except SessionExpired:
        raise
    except APIError:
        new_balance = None

    if new_balance is not None:
        send(
            chat_id,
            f"💰 الرصيد الجديد: {money(new_balance)} نقطة",
            markup=MAIN_KEYBOARD,
        )
    else:
        send(chat_id, "افتح التطبيق وشوف الرصيد الجديد.", markup=MAIN_KEYBOARD)


# ==========================================
# موجّه الرسائل
# ==========================================

def handle_message(message):
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    user = message.get("from") or {}
    user_id = user.get("id")
    text = (message.get("text") or "").strip()

    if chat_id is None or user_id is None:
        return

    if not allowed(user_id):
        if OWNER_ID is None:
            send(
                chat_id,
                "⚙️ البوت لسه مش مظبوط.\n\n"
                f"رقم تيليجرام بتاعك: {user_id}\n\n"
                "حطه في متغير البيئة OWNER_ID عند الاستضافة، وبعدها البوت هيشتغل عادي.",
            )
        else:
            send(
                chat_id,
                "هذا البوت خاص.\n"
                f"رقمك في تيليجرام: {user_id}\n"
                "(لو ده رقمك، حطه في OWNER_ID عند الاستضافة.)",
            )
        return

    if OWNER_ID is None:
        send(
            chat_id,
            "⚙️ البوت لسه مش مظبوط.\n\n"
            f"رقم تيليجرام بتاعك: {user_id}\n\n"
            "حطه في متغير البيئة OWNER_ID عند الاستضافة (اسم المتغير بالحرف: OWNER_ID).\n"
            "بعدها اعمل Redeploy وهتلاقي البوت شغال.",
        )
        return

    if not text:
        send(chat_id, "ابعت رسالة نصية أو استخدم الأزرار.")
        return

    session = session_for(chat_id)
    lowered = text.lower()

    # أوامر المنيو بتلغي أي خطوة ناقصة
    if lowered.startswith("/start") or lowered in ("start", "ابدأ"):
        session.stage = None
        send(chat_id, menu_text(session), markup=MAIN_KEYBOARD)
        send(chat_id, HELP_TEXT)
        return

    if lowered.startswith("/help") or lowered in ("help", "مساعدة"):
        send(chat_id, HELP_TEXT, markup=MAIN_KEYBOARD)
        return

    if lowered.startswith("/id"):
        send(chat_id, f"رقمك في تيليجرام: {user_id}")
        return

    if "خروج" in lowered or lowered.startswith("/logout"):
        was_logged = session.api is not None
        session.reset_login()
        send(
            chat_id,
            "🚪 قفلت الجلسة." if was_logged else "مفيش جلسة مفتوحة أصلاً.",
            markup=MAIN_KEYBOARD,
        )
        return

    if "استبدل" in lowered or "سحب" in lowered or lowered.startswith("/redeem"):
        if not require_login(chat_id, session):
            return
        session.stage = None
        try:
            op_redeem_start(chat_id, session)
        except SessionExpired:
            session.reset_login()
            require_login(chat_id, session)
        return

    if "اجمع" in lowered or "جمع" in lowered or lowered.startswith("/collect"):
        if not require_login(chat_id, session):
            return
        session.stage = None
        try:
            op_collect(chat_id, session)
        except SessionExpired:
            session.reset_login()
            require_login(chat_id, session)
        return

    if "باق" in lowered or lowered.startswith("/packages"):
        if not require_login(chat_id, session):
            return
        session.stage = None
        try:
            op_packages(chat_id, session)
        except SessionExpired:
            session.reset_login()
            require_login(chat_id, session)
        return

    if "رصيد" in lowered or lowered.startswith("/balance"):
        if not require_login(chat_id, session):
            return
        session.stage = None
        try:
            op_balance(chat_id, session)
        except SessionExpired:
            session.reset_login()
            require_login(chat_id, session)
        return

    # لو بعت رقم موبايل من غير ما يضغط زر: نبدأ الدخول على طول
    if session.stage is None and session.api is None:
        try:
            format_phone(text)
        except ValueError:
            pass
        else:
            handle_phone(chat_id, session, text)
            return

    # خطوات تسجيل الدخول
    if session.stage == "phone":
        handle_phone(chat_id, session, text)
        return

    if session.stage == "otp":
        handle_otp(chat_id, session, message, text)
        return

    send(chat_id, menu_text(session), markup=MAIN_KEYBOARD)


def handle_phone(chat_id, session, text):
    try:
        phone = format_phone(text)
    except ValueError:
        send(
            chat_id,
            "❌ الرقم مش شكله صح.\n"
            "ابعت رقم مصري 11 رقم يبدأ بـ 010 أو 011 أو 012 أو 015.",
        )
        return

    api = TwistAPI()
    try:
        api.send_otp(phone)
    except (APIError, UncertainResult) as exc:
        api.close()
        send(chat_id, f"❌ الخادم رفض إرسال الكود.\n{exc}")
        return

    session.api = api
    session.phone = phone
    session.pending_phone = phone
    session.stage = "otp"
    session.otp_attempts = 0

    send(
        chat_id,
        f"📩 بعتنا كود على {mask_phone(phone)}\n\n"
        "ابعته هنا (من 4 لـ 8 أرقام).\n"
        "الكود بيتحذف من الشات بعد الاستخدام.",
    )


def handle_otp(chat_id, session, message, text):
    code = re.sub(r"\D", "", str(text).translate(DIGITS_MAP))

    if not re.fullmatch(r"\d{4,8}", code):
        send(chat_id, "الكود أرقام بس، من 4 لـ 8 أرقام.")
        return

    if session.api is None:
        session.reset_login()
        require_login(chat_id, session)
        return

    try:
        session.api.verify_otp(code)
    except SessionExpired:
        session.reset_login()
        send(chat_id, "الجلسة قفلت. ابعت الرقم تاني.")
        session.stage = "phone"
        return
    except (APIError, UncertainResult) as exc:
        session.otp_attempts += 1
        if session.otp_attempts >= 3:
            session.reset_login()
            session.stage = "phone"
            send(
                chat_id,
                f"❌ الكود اترفض 3 مرات.\n{exc}\n\nابعت الرقم من الأول عشان نبعت كود جديد.",
            )
            return
        send(chat_id, f"❌ الكود اترفض.\n{exc}\n\nجرب تاني أو ابعت /start من الأول.")
        return

    # الكود اتبعت في الشات: بنمسح رسالته
    if message.get("message_id"):
        delete_message(chat_id, message["message_id"])

    session.stage = None
    session.otp_attempts = 0
    session.pending_phone = None

    send(
        chat_id,
        f"✅ دخلت بحساب {mask_phone(session.phone)}\n\n" + HELP_TEXT,
        markup=MAIN_KEYBOARD,
    )


def handle_callback(callback):
    callback_id = callback.get("id")
    user = callback.get("from") or {}
    user_id = user.get("id")
    message = callback.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    data = str(callback.get("data") or "")

    if user_id is None or chat_id is None:
        return

    if OWNER_ID is None or int(user_id) != OWNER_ID:
        answer_callback(callback_id, "هذا البوت خاص.", alert=True)
        return

    session = session_for(chat_id)

    if data == "c":
        answer_callback(callback_id, "اتلغى.")
        try:
            tg("editMessageReplyMarkup", chat_id=chat_id, message_id=message.get("message_id"))
        except TgError:
            pass
        send(chat_id, "اتلغى.", markup=MAIN_KEYBOARD)
        return

    if data.startswith("p:"):
        answer_callback(callback_id)
        index = to_int(data[2:], -1)
        try:
            op_redeem_confirm(chat_id, session, index)
        except SessionExpired:
            session.reset_login()
            require_login(chat_id, session)
        except Exception:
            traceback.print_exc()
            send(chat_id, "حصل خطأ غير متوقع، جرب تاني.")
        return

    if data.startswith("ok:"):
        answer_callback(callback_id, "تمام، بنفذ...")
        index = to_int(data[3:], -1)
        try:
            op_redeem_execute(chat_id, session, index)
        except SessionExpired:
            session.reset_login()
            require_login(chat_id, session)
        except Exception:
            traceback.print_exc()
            send(chat_id, "حصل خطأ غير متوقع. راجع التطبيق الرسمي قبل أي محاولة تانية.")
        return

    answer_callback(callback_id)


def handle_update(update):
    if "message" in update:
        handle_message(update["message"])
    elif "callback_query" in update:
        handle_callback(update["callback_query"])


# ==========================================
# سيرفر صحي + إبقاء الخدمة صاحية
# ==========================================

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"ALI TWIST BOT is running"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()

    def log_message(self, *args):
        pass


def start_health_server():
    if not PORT:
        return

    try:
        server = ThreadingHTTPServer(("0.0.0.0", PORT), HealthHandler)
    except OSError as exc:
        print(f"تحذير: تعذر فتح البورت {PORT}: {exc}")
        return

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(f"Health server على البورت {PORT}")


def start_keepalive():
    if not KEEPALIVE_URL:
        print("مفيش KEEPALIVE_URL، الخدمة ممكن تنام لو الاستضافة بتنيّم الخدمات المجانية.")
        return

    url = KEEPALIVE_URL if "://" in KEEPALIVE_URL else "https://" + KEEPALIVE_URL
    interval = max(3, KEEPALIVE_MINUTES) * 60

    def loop():
        while True:
            time.sleep(interval)
            try:
                requests.get(url, timeout=30)
            except Exception:
                pass

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    print(f"Keepalive كل {KEEPALIVE_MINUTES} دقيقة على {url}")


# ==========================================
# التشغيل
# ==========================================

def run_polling():
    offset = None
    backoff = 3

    while True:
        params = {
            "timeout": 50,
            "allowed_updates": json.dumps(["message", "callback_query"]),
        }
        if offset is not None:
            params["offset"] = offset

        try:
            updates = tg("getUpdates", http_timeout=70, **params)
            backoff = 3
        except TgError as exc:
            print(f"getUpdates: {exc}")
            if exc.code == 409:
                print("في نسخة تانية من البوت شغالة بنفس التوكن.")
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)
            continue

        for update in updates or []:
            offset = update.get("update_id", 0) + 1
            try:
                handle_update(update)
            except Exception:
                traceback.print_exc()


def main():
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass

    if not BOT_TOKEN:
        print("لازم تحط BOT_TOKEN في متغيرات البيئة (توكن البوت من BotFather).")
        return 1

    print(f"ALI TWIST BOT {VERSION}")
    print(f"التوكن: ...{BOT_TOKEN[-6:] if len(BOT_TOKEN) > 6 else '****'}")
    if OWNER_ID is None:
        print("تحذير: OWNER_ID مش متظبط. البوت هيقول لأي حد رقمه ويرفض الأوامر.")
    else:
        print(f"صاحب البوت: {OWNER_ID}")

    start_health_server()
    start_keepalive()

    try:
        tg("deleteWebhook", drop_pending_updates=True)
        me = tg("getMe")
        print(f"البوت شغال: @{me.get('username')}")
    except TgError as exc:
        print(f"تحذير عند التشغيل: {exc}")

    try:
        run_polling()
    except KeyboardInterrupt:
        print("اتوقف.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
