# Help texts. Mixed Markdown + HTML is fine: the bot uses the DEFAULT parse
# mode. <blockquote expandable> is a collapsible quote (tap to expand).

HELP_TXT = """📖 **Help · Restricted Content Download Bot**

🚀 **Quick start**
<blockquote>1. Join @idfinderpro (required)
2. /login with your Telegram account
3. Send any Telegram post link
4. Get your file!</blockquote>
📥 **Links I understand**
<blockquote expandable>• Public post: <code>https://t.me/channel/123</code>
• Private post: <code>https://t.me/c/1234567890/123</code>
• Topic post: <code>https://t.me/c/1234567890/117/338</code>
• Bot chat: <code>https://t.me/b/botusername/123</code>
• Range (batch): <code>https://t.me/channel/100-110</code>
• Comment: <code>https://t.me/channel/123?comment=456</code>
• Public & private supergroups work too
• <code>telegram.me</code> links work too</blockquote>
📦 **Big files**
<blockquote>Free: files up to <b>2 GB</b>. 💎 Premium: up to <b>4 GB</b>. Anything over 2 GB is sent in parts: videos as playable parts, other files as <code>.001</code>/<code>.002</code> volumes (I'll tell you how to join them).</blockquote>
💎 **Limits:** free users have a daily limit, Premium is unlimited → /premium

📤 /destinations: post every file to your channels, groups or forum topics
🔁 /sync (Premium): copy every new post of a channel automatically
⚙️ /settings: captions, thumbnails, filters and more

Tap a button below for details."""

DOWNLOAD_HELP = """📥 **How to Download**

🔗 **Public channels** — just send the post link:
<code>https://t.me/channelname/123</code>

🔒 **Private channels / groups**
<blockquote>1. /login first
2. If your account isn't a member yet, send the invite link (<code>https://t.me/+AbCd...</code>) and I'll join with your account
3. Send the post link: <code>https://t.me/c/123456789/100</code></blockquote>
🧵 **Topics (forums):** <code>https://t.me/c/123456789/117/338</code> works as-is.

🤖 **Bot chats:** <code>https://t.me/b/botusername/4321</code>

📦 **Batch:** add a range → <code>https://t.me/channel/1-50</code>
<blockquote expandable>• Files are processed one by one
• Tap ⏹ Cancel on the progress message or send /cancel to stop
• Spaces don't matter: <code>1 - 10</code> works
• Failed/skipped files don't count towards your daily limit
• You get one summary at the end with any errors listed
• Albums: turn on 🖼 Albums in /settings to get grouped posts as one album (off by default)
• If the bot restarts, your batch continues by itself</blockquote>
💬 **Comments & groups:** <code>https://t.me/channel/123?comment=456</code> downloads a comment; public and private supergroup links work like channels.
🗂 **Files over 2 GB (up to 4 GB) · 💎 Premium**
<blockquote expandable>Telegram bots can only send 2 GB per file, so bigger files arrive in parts.
• Videos: playable parts (Part 1/2, Part 2/2)
• Other files: <code>name.ext.001</code>, <code>name.ext.002</code> — open the .001 file with 7-Zip / ZArchiver, or run <code>copy /b</code> (Windows) / <code>cat</code> (Linux, Mac) to join them</blockquote>"""

PREMIUM_HELP = """💎 **Premium Membership**

✨ **Benefits**
<blockquote>✅ Unlimited downloads per day
✅ Batches of up to 20,000 posts
✅ Files up to 4 GB (free: 2 GB)
✅ Up to 5 upload destinations (channels, groups, topics)
✅ 🔁 Auto-sync: new posts copied automatically
✅ Priority support</blockquote>
💳 **How to upgrade**
<blockquote>1. /premium → choose a plan
2. Pay with ⭐ Telegram Stars, UPI, crypto (@CryptoBot) or contact the admin
3. Stars and crypto activate instantly; UPI/manual payments get a redeem code
🔁 Monthly Stars subscription renews by itself: /subscription
4. <code>/redeem YOUR_CODE</code></blockquote>
💡 Codes and payments <b>extend</b> your current plan, so they stack.

📊 Check your plan anytime with /status."""

COMMANDS_HELP = """⚙️ **Commands**

📥 **Main**
<blockquote>/start — Home & your status
/help — This help menu
/status — Plan, usage & running download
/login — Login with your Telegram account
/logout — Remove your session
/cancel — Stop the current download</blockquote>
💎 **Premium**
<blockquote>/premium — Plans & upgrade
/subscription — Monthly Stars auto-renew
/sync — Auto-copy new posts of a channel
/redeem — Redeem a premium code</blockquote>
🎯 **Advanced**
<blockquote expandable>/settings — Forward to your channel, custom captions ({filename}, {caption}, {IndexCount}), thumbnails, filename suffix, replace words, file type filters, send as document
/destinations — Channels, groups & forum topics that get every file
/batch — Batch download guide</blockquote>
📞 Developer: @tataa_sumo · Channel: @idfinderpro"""
