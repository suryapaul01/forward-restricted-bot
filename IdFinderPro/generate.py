from pyrogram.types import Message
from pyrogram import Client, filters
from pyrogram.errors import (
    ApiIdInvalid,
    PhoneNumberInvalid,
    PhoneCodeInvalid,
    PhoneCodeExpired,
    SessionPasswordNeeded,
    PasswordHashInvalid,
    FloodWait,
    ListenerTimeout,
)
from config import API_ID, API_HASH
from database.db import db
from utils.rich import celebrate, esc

SESSION_STRING_SIZE = 351


@Client.on_message(filters.private & ~filters.forwarded & filters.command(["logout"]))
async def logout(client, message):
    user_data = await db.get_session(message.from_user.id)
    if user_data is None:
        await message.reply("❌ **You are not logged in!**\n\nUse /login to authenticate first.")
        return
    await db.set_session(message.from_user.id, session=None)
    await message.reply("✅ **Logged out successfully!**\n\n> Your session has been removed. Use /login anytime to login again.")


def _is_cancel(msg) -> bool:
    return bool(msg and msg.text and msg.text.strip().lower() == "/cancel")


@Client.on_message(filters.private & ~filters.forwarded & filters.command(["login"]))
async def main(bot: Client, message: Message):
    user_id = int(message.from_user.id)
    if await db.get_session(user_id) is not None:
        await message.reply("✅ **You are already logged in!**\n\nUse /logout first if you want to switch accounts.")
        return

    if not await db.is_user_exist(user_id):
        await db.add_user(user_id, message.from_user.first_name)

    client = None
    try:
        phone_number_msg = await bot.ask(
            chat_id=user_id,
            text=(
                "📱 **Login to Your Account**\n\n"
                "Send your phone number with country code.\n\n"
                "> **Example:** `+1234567890`\n\n"
                "💡 Send /cancel to stop anytime."
            ),
            filters=filters.text,
            timeout=300,
        )
        if _is_cancel(phone_number_msg):
            return await phone_number_msg.reply('❌ **Login cancelled!**')
        phone_number = phone_number_msg.text.strip().replace(" ", "")

        client = Client(name=f"login_{user_id}", api_id=API_ID, api_hash=API_HASH, in_memory=True)
        await client.connect()
        await phone_number_msg.reply("📨 **Sending OTP...**")

        try:
            code = await client.send_code(phone_number)
        except PhoneNumberInvalid:
            return await phone_number_msg.reply('❌ **Invalid phone number!**\n\nCheck the number and country code, then try /login again.')
        except FloodWait as e:
            return await phone_number_msg.reply(f'⏳ **Too many attempts.** Telegram asks you to wait {e.value} seconds before trying again.')
        except ApiIdInvalid:
            return await phone_number_msg.reply('❌ **Bot configuration error** (API ID/HASH invalid). Please contact the admin.')

        phone_code_msg = await bot.ask(
            user_id,
            "🔐 **Enter OTP**\n\n"
            "Check your Telegram app for the login code.\n\n"
            "> If the code is `12345`, send it as `1 2 3 4 5`\n"
            "> (spaces stop Telegram from expiring the code)\n\n"
            "💡 Send /cancel to stop anytime.",
            filters=filters.text,
            timeout=600,
        )
        if _is_cancel(phone_code_msg):
            return await phone_code_msg.reply('❌ **Login cancelled!**')

        try:
            phone_code = phone_code_msg.text.replace(" ", "")
            await client.sign_in(phone_number, code.phone_code_hash, phone_code)
        except PhoneCodeInvalid:
            return await phone_code_msg.reply('❌ **Invalid OTP!**\n\nPlease use /login to try again.')
        except PhoneCodeExpired:
            return await phone_code_msg.reply('⏰ **OTP expired!**\n\nUse /login to get a new code.')
        except SessionPasswordNeeded:
            two_step_msg = await bot.ask(
                user_id,
                "🔒 **Two-Step Verification**\n\n"
                "Your account has 2FA enabled. Send your password.\n\n"
                "💡 Send /cancel to stop anytime.",
                filters=filters.text,
                timeout=300,
            )
            if _is_cancel(two_step_msg):
                return await two_step_msg.reply('❌ **Login cancelled!**')
            try:
                await client.check_password(password=two_step_msg.text)
            except PasswordHashInvalid:
                return await two_step_msg.reply('❌ **Invalid password!**\n\nUse /login to try again.')
            finally:
                # Don't leave the password sitting in the chat
                try:
                    await two_step_msg.delete()
                except Exception:
                    pass

        string_session = await client.export_session_string()
        if len(string_session) < SESSION_STRING_SIZE:
            return await message.reply('❌ **Invalid session string!**\n\nPlease try /login again.')

        await db.set_session(user_id, session=string_session)

    except ListenerTimeout:
        return await bot.send_message(user_id, "⌛ **Login timed out.**\n\nSend /login to start again.")
    except Exception as e:
        return await bot.send_message(user_id, f"❌ **Login Error:**\n<code>{esc(e)}</code>\n\nPlease try /login again or contact support.")
    finally:
        if client is not None and client.is_connected:
            try:
                await client.disconnect()
            except Exception:
                pass

    success_msg = (
        "✅ **Login Successful!**\n\n"
        "Your account has been authenticated.\n\n"
        "**🎉 You can now:**\n"
        "> • Download restricted content\n"
        "> • Access private channels & topics\n"
        "> • Use batch downloads (files up to 4 GB)\n\n"
        "💡 **Tip:** If you get AUTH KEY errors, use /logout then /login again.\n\n"
        "**Ready?** Send me any Telegram post link!"
    )
    await celebrate(bot, user_id, success_msg, effect="🎉")
