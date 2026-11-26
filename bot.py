import asyncio
import os
import random
import re
import string
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import discord
from discord.ext import commands
from playwright.async_api import async_playwright

TOKEN = os.getenv("DISCORD_TOKEN", "YOUR_DISCORD_BOT_TOKEN")
PORT = int(os.getenv("PORT", "10000"))

intents = discord.Intents.default()
intents.message_content = True

bot = commands.Bot(command_prefix=".", intents=intents)

# Lưu bộ đếm đuôi alias theo từng user_id + email gốc trong phiên chạy
email_counters: dict[tuple[int, str], int] = {}


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"OK")

    def log_message(self, format, *args):
        return


def start_health_server():
    server = HTTPServer(("0.0.0.0", PORT), HealthHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()


def next_alias_email(user_id: int, base_email: str) -> str:
    """Biến đổi testtonyy1@gmail.com -> testtonyy1.1@gmail.com, testtonyy1.2@gmail.com..."""
    match = re.match(r"^([^@+]+)(\+[^@]+)?@(.+)$", base_email.strip())
    if not match:
        return base_email.strip()

    local_part, _, domain = match.groups()
    key = (user_id, base_email.strip().lower())
    current = email_counters.get(key, 0) + 1
    email_counters[key] = current
    return f"{local_part}.{current}@{domain}"


def generate_password(length: int = 14) -> str:
    chars = string.ascii_letters + string.digits + "!@#$%"
    return "".join(random.choice(chars) for _ in range(length))


async def wait_user_input(ctx: commands.Context, prompt: str, timeout: int = 180) -> str | None:
    await ctx.send(prompt)

    def check(m: discord.Message) -> bool:
        return m.author.id == ctx.author.id and m.channel.id == ctx.channel.id

    try:
        msg = await bot.wait_for("message", check=check, timeout=timeout)
        return msg.content.strip()
    except asyncio.TimeoutError:
        await ctx.send("Hết thời gian chờ phản hồi. Đã hủy phiên `.RegVsphone`.")
        return None


@bot.event
async def on_ready():
    print(f"Bot đã đăng nhập: {bot.user} (ID: {bot.user.id})")


@bot.command(name="RegVsphone")
async def reg_vsphone(ctx: commands.Context):
    invite_code = await wait_user_input(
        ctx,
        "**[1/3] Vui lòng nhập Mã mời VSPhone:**",
    )
    if not invite_code:
        return

    base_email = await wait_user_input(
        ctx,
        "**[2/3] Vui lòng nhập Email gốc** (VD: `testtonyy1@gmail.com`):",
    )
    if not base_email:
        return

    target_email = next_alias_email(ctx.author.id, base_email)
    password = generate_password()
    invite_url = f"https://www.vsphone.com/invite/{invite_code}"

    await ctx.send(f"Đang mở trình duyệt và truy cập `{invite_url}` với email `{target_email}`...")

    playwright = None
    browser = None
    try:
        playwright = await async_playwright().start()
        browser = await playwright.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
        )
        context = await browser.new_context(
            viewport={"width": 412, "height": 915},
            user_agent=(
                "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"
            ),
        )
        page = await context.new_page()

        await page.goto(invite_url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(1500)

        email_input = page.locator("input[placeholder*='email' i], input[type='email']").first
        await email_input.wait_for(state="visible", timeout=15000)
        await email_input.fill(target_email)

        send_code_btn = page.get_by_role("button", name="Nhận mã xác minh")
        if await send_code_btn.count() == 0:
            send_code_btn = page.locator("button:has-text('Nhận mã xác minh'), text='Nhận mã xác minh'").first
        await send_code_btn.click()

        verify_code = await wait_user_input(
            ctx,
            f"Đã gửi yêu cầu mã tới `{target_email}`.\n**[3/3] Vui lòng nhập Mã xác minh:**",
        )
        if not verify_code:
            return

        code_input = page.locator("input[placeholder*='mã' i], input[placeholder*='xác minh' i]").first
        await code_input.fill(verify_code)

        pass_input = page.locator("input[type='password'], input[placeholder*='mật khẩu' i]").first
        await pass_input.fill(password)

        checkbox = page.locator("input[type='checkbox']").first
        if await checkbox.count() > 0 and not await checkbox.is_checked():
            await checkbox.check(force=True)

        submit_btn = page.get_by_role("button", name="Đăng ký và đăng nhập")
        if await submit_btn.count() == 0:
            submit_btn = page.locator("button:has-text('Đăng ký'), button:has-text('đăng nhập')").first
        await submit_btn.click()

        await page.wait_for_timeout(3000)

        await ctx.send(
            "Đã hoàn tất thao tác gửi form đăng ký:\n"
            f"- **URL:** `{page.url}`\n"
            f"- **Email:** `{target_email}`\n"
            f"- **Mật khẩu:** `{password}`"
        )

    except Exception as exc:
        await ctx.send(f"Lỗi trong quá trình thực thi: `{type(exc).__name__}: {exc}`")
    finally:
        if browser:
            await browser.close()
        if playwright:
            await playwright.stop()


if __name__ == "__main__":
    start_health_server()
    bot.run(TOKEN)
