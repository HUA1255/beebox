"""Manual experiment for #51. Run python -m scripts.probe_bilibili_web.

Only the local window displays the QR. Never load BeeBox settings or persist
the session. A successful check without a refresh does not prove renewal.
"""
import asyncio
import logging
from urllib.parse import parse_qs, urlsplit

import aiohttp
from bilibili_api import Credential
from bilibili_api.login_v2 import API, Api
from bilibili_api.utils.network import HEADERS

WEB = API["qrcode"]["web"]
FIELDS = ("SESSDATA", "bili_jct", "DedeUserID")


async def callback(url):
    # Do not follow arbitrary redirects or transfer the ticket to another host.
    async with aiohttp.ClientSession(headers=HEADERS) as session:
        async with session.get(url, allow_redirects=False) as response:
            print("callback_http", response.status, flush=True)
            if response.status not in (200, 302):
                raise ValueError("callback rejected")
            return {k: response.cookies[k].value for k in FIELDS if k in response.cookies}


async def complete(data, exchange=callback):
    if data.get("code") != 0:
        return "unexpected_status"
    url = data.get("url", "")
    parsed = urlsplit(url)
    query = parse_qs(parsed.query)
    if parsed.scheme != "https" or parsed.fragment:
        return "unexpected_callback"
    if parsed.netloc == "passport.biligame.com" and parsed.path == "/x/passport-login/web/crossDomain":
        if len(query.get("ticket", [])) != 1:
            return "missing_ticket"
        values = await exchange(url)
    elif parsed.netloc == "passport.bilibili.com" and parsed.path == "/x/passport-login/web/crossDomain":
        values = {k: query[k][0] for k in FIELDS if k in query}
    else:
        return "unexpected_callback"
    if not all(values.get(k) for k in FIELDS):
        return "incomplete_login"
    cred = Credential(sessdata=values["SESSDATA"], bili_jct=values["bili_jct"],
                      dedeuserid=values["DedeUserID"], ac_time_value=data.get("refresh_token"))
    print("check_valid", flush=True)
    if not await cred.check_valid():
        return "login_rejected"
    if not cred.ac_time_value:
        return "valid_without_refresh_token"
    print("check_refresh", flush=True)
    if not await cred.check_refresh():
        return "valid_not_due"
    print("renewing", flush=True)
    await cred.refresh()
    return "renewed" if await cred.check_valid() and cred.ac_time_value else "renewal_unverified"


async def probe(show, status):
    status("正在获取二维码", "generate")
    result = await Api(credential=Credential(), **WEB["get_qrcode_and_token"]).result
    link = urlsplit(result["url"])
    if link.scheme != "https" or link.netloc not in ("account.bilibili.com", "passport.bilibili.com"):
        return "unexpected_qr"
    show(result["url"])
    status("请用哔哩哔哩 App 扫码", "waiting")
    async with asyncio.timeout(180):
        while True:
            await asyncio.sleep(2)
            data = await Api(credential=Credential(), **WEB["get_events"]).update_params(
                qrcode_key=result["qrcode_key"]
            ).result
            code = data.get("code")
            if code == 86101:
                continue
            if code == 86090:
                status("已扫码，请在手机上确认", "scanned")
                continue
            if code == 86038:
                return "expired"
            break
    show(None)
    status("正在验证实验登录", "checking")
    async with asyncio.timeout(35):
        return await complete(data)


async def main():
    import tkinter as tk
    import qrcode
    from PIL import ImageTk

    root = tk.Tk()
    root.title("BeeBox · B 站 Web 登录实验 #51")
    root.attributes("-topmost", True)
    label = tk.Label(root, font=("Microsoft YaHei", 13), pady=12)
    label.pack()
    panel = tk.Label(root)
    panel.pack()
    tk.Label(root, text="只验证本次授权，不更新服务登录。请勿分享二维码。", padx=20).pack()

    def show(url):
        panel.image = ImageTk.PhotoImage(qrcode.make(url, box_size=6).get_image()) if url else None
        panel.configure(image=panel.image or "")

    def status(message, stage):
        label.configure(text=message)
        print(stage, flush=True)

    task = asyncio.create_task(probe(show, status))
    root.protocol("WM_DELETE_WINDOW", task.cancel)
    tk.Button(root, text="取消", command=task.cancel).pack(pady=12)
    try:
        while not task.done():
            root.update()
            await asyncio.sleep(0.05)
        result = task.result()
    except asyncio.CancelledError:
        result = "cancelled"
    except TimeoutError:
        result = "timeout"
    except Exception as exc:
        result = "error_" + type(exc).__name__
    finally:
        root.destroy()
    print(result, flush=True)
    return 0 if result in ("valid_not_due", "renewed") else 1


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    raise SystemExit(asyncio.run(main()))
