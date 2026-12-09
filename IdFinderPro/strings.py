# Help texts. Mixed Markdown + HTML is fine: the bot uses the DEFAULT parse
# mode. <blockquote expandable> is a collapsible quote (tap to expand).
# <pre> blocks are monospace tables: keep them emoji-free so columns line up.

HELP_TXT = """📖 **Help**
<blockquote>⚡ Send me any Telegram link and I send the post back to you, even when saving and forwarding are turned off.</blockquote>

🚀 **Quick start**
<blockquote>1️⃣ Join @idfinderpro
2️⃣ /login (only needed for private chats and stories)
3️⃣ Send a link
4️⃣ Get your file ✅</blockquote>

🔗 **Links I understand**
<pre>Post     t.me/channel/123
Batch    t.me/channel/100-150
Private  t.me/c/1234567890/55
Topic    t.me/c/1234567890/117/338
Story    t.me/username/s/7
Comment  t.me/channel/123?comment=4
Bot      t.me/b/botusername/42</pre>
📋 Send more links while one runs: they wait in /queue and start by themselves.

📦 **Files:** free up to 2 GB · 💎 Premium up to 4 GB (sent in parts)
🎁 **Free Premium:** invite friends with /refer
⚙️ **Make it yours:** /settings · 📤 /destinations · 🔁 /sync

Tap a button below for details 👇"""

DOWNLOAD_HELP = """📥 **How to download**

🔗 **Public channels and groups**
<blockquote>Just send the link: <code>https://t.me/channelname/123</code>
No login needed.</blockquote>

🔒 **Private channels, groups and bots**
<blockquote>1. /login first
2. Not a member yet? Send the invite link (<code>t.me/+AbCd…</code>) and I'll join with your account
3. Send the post link: <code>t.me/c/123456789/100</code></blockquote>

📖 **Stories**
<blockquote>Send <code>t.me/username/s/12</code> (or a range <code>s/10-15</code>). Needs /login, and your account must be able to see the story.</blockquote>

📦 **Batches**
<blockquote expandable>• Add a range: <code>t.me/channel/1-50</code> (spaces are fine)
• ⏹ Cancel on the progress message, or /cancel
• Empty, skipped and failed posts don't use your daily limit
• One summary at the end, with any errors listed
• 🖼 Albums: turn on in /settings to get grouped posts as one album
• If the bot restarts, your batch continues by itself</blockquote>

📋 **Queue**
<blockquote expandable>Send more links while a download runs: they wait their turn and start by themselves.
• Free: 3 waiting links · 💎 Premium: 10, and first in line for a free slot
• /queue to see or remove them</blockquote>

🗂 **Files over 2 GB (up to 4 GB) · 💎 Premium**
<blockquote expandable>Telegram bots can send at most 2 GB per file, so bigger files arrive in parts.
• Videos: playable parts (Part 1/2, Part 2/2)
• Other files: <code>name.ext.001</code>, <code>.002</code> … open the .001 with 7-Zip / ZArchiver, or join them with <code>copy /b</code> (Windows) or <code>cat</code> (Linux, Mac)</blockquote>"""

PREMIUM_HELP = """💎 **Premium**

<pre>                Free     Premium
Downloads/day   limit    unlimited
Batch size      limit    20,000
File size       2 GB     4 GB
Queue           3        10
Slot priority   -        first
Destinations    1        5
Auto-sync       -        yes
Gift days       -        yes</pre>
💳 **How to upgrade**
<blockquote>1. /premium → choose a plan
2. Pay with ⭐ Telegram Stars, 🇮🇳 UPI (scan the QR) or crypto (@CryptoBot)
3. Stars and crypto are instant. UPI: tap <b>I've paid</b>, send the 12-digit UTR, Premium starts once it's checked
🔁 Monthly Stars subscription renews by itself: /subscription</blockquote>

🎁 **Get it free**
<blockquote>• /refer: invite friends, earn Premium days
• /token: free users can unlock extra downloads for today (when enabled)
• Friends with Premium can gift you days: <code>/gift YOUR_ID DAYS</code></blockquote>
💡 Payments and gifts <b>add</b> days on top of your current plan."""

COMMANDS_HELP = """📋 **Commands**

📥 **Main**
<blockquote>/start · Home
/help · This guide
/status · Plan, usage, running download
/queue · Links waiting their turn
/cancel · Stop the current download
/login · /logout · Your account</blockquote>

💎 **Premium & rewards**
<blockquote>/premium · Plans and payment
/subscription · Monthly Stars auto-renew
/redeem · Use a Premium code
/refer · Invite friends, earn Premium
/gift · Give Premium days to a friend
/token · Free extra downloads for today</blockquote>

⚙️ **Your setup**
<blockquote expandable>/settings · Captions ({filename}, {caption}, {IndexCount}), thumbnail, name suffix, replace words, file types, albums, send as document
/destinations · Channels, groups and forum topics that get every file
/sync · 💎 Copy new posts of a channel automatically
/batch · Batch guide</blockquote>

📞 Developer: @tataa_sumo · 📢 Channel: @idfinderpro"""
