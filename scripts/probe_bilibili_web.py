"""Manual experiment for #51. Run python -m scripts.probe_bilibili_web.

Only the local window displays the QR. Never load BeeBox settings or persist
the session. A successful check without a refresh does not prove renewal.
"""
import asyncio
import logging
from backend.services.bilibili_login.web import authorize, generate, poll


async def complete(data):
    cred = await authorize(data)
    if isinstance(cred, str):
        return cred
    print("check_refresh", flush=True)
    if not await cred.check_refresh():
        return "valid_not_due"
    print("renewing", flush=True)
    await cred.refresh()
    return "renewed" if await cred.check_valid() and cred.ac_time_value else "renewal_unverified"


async def probe(show, status):
    status("正在获取二维码", "generate")
    url, key = await generate()
    show(url)
    status("请用哔哩哔哩 App 扫码", "waiting")
    async with asyncio.timeout(180):
        while True:
            await asyncio.sleep(2)
            data = await poll(key)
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
