# 📥 Restricted Content Download Bot

<div align="center">

[![Python](https://img.shields.io/badge/Python-3.13+-blue.svg)](https://www.python.org/downloads/)
[![Pyrogram](https://img.shields.io/badge/Pyrogram-Latest-green.svg)](https://github.com/pyrogram/pyrogram)
[![MongoDB](https://img.shields.io/badge/MongoDB-Compatible-green.svg)](https://www.mongodb.com/)
[![License](https://img.shields.io/badge/License-Educational-red.svg)](#license)

**Professional Telegram Bot for Downloading Restricted Content**

[Features](#-features) • [Installation](#-installation) • [Commands](#-commands) • [Configuration](#-configuration) • [Deployment](#-deployment)

</div>

---

## 📋 Table of Contents

- [Overview](#overview)
- [✨ Features](#-features)
- [🚀 Quick Start](#-quick-start)
- [📋 Commands](#-commands)
- [💰 Premium Pricing](#-premium-pricing)
- [📥 How to Download](#-how-to-download)
- [⚙️ Configuration](#-configuration)
- [🗄️ Database Structure](#-database-structure)
- [📦 Installation](#-installation)
- [📂 Project Structure](#-project-structure)
- [🔧 Technical Details](#-technical-details)
- [🚀 Deployment](#-deployment)
- [🐛 Troubleshooting](#-troubleshooting)
- [📞 Support](#-support)

---

## Overview

A high-performance Telegram bot designed to download restricted content from private channels, groups, and bots with advanced features like:

- 🔐 **Secure Authentication** - Session-based login
- 💎 **Premium System** - Unlimited downloads for premium users
- 📤 **Channel Forwarding** - Auto-upload with custom settings
- 📝 **Smart Captions** - Dynamic variables support
- 🎬 **Media Control** - Custom thumbnails & metadata
- 🏷️ **File Filters** - Choose which content types to forward
- ⚡ **Batch Processing** - Download up to 20,000 files at once (Premium)
- 📦 **Send as Document/Media** - Toggle upload type
- ♻️ **Word Replacement** - Auto replace/remove words in captions and filenames

**Made by:** [@tataa_sumo](https://t.me/tataa_sumo)  
**Channel:** [@idfinderpro](https://t.me/idfinderpro)

---

## ✨ Features

### 🔐 **Authentication System**
- ✅ Secure login with Telegram account
- ✅ Session-based authentication
- ✅ Auto-join private channels via invite links
- ✅ Session management with `/login` and `/logout`

### 💎 **Premium Membership**
| Plan | Downloads/Day | Features |
|------|:-------------:|----------|
| **Free** | 10 | Basic downloads, 10 files/batch |
| **Premium** | Unlimited | Advanced settings + 20,000 files/batch |

**Pricing:**
- ₹10 - 1 Day
- ₹40 - 7 Days
- ₹100 - 30 Days

**Code Redemption:** Codes EXTEND existing subscriptions!

### 📥 **Download Capabilities**
- ✅ Download from private channels
- ✅ Download from public channels
- ✅ Download from bots
- ✅ Batch download support (ranges)
- ✅ Original filename preservation
- ✅ Auto file cleanup
- ✅ Horizontal progress bars
- ✅ Real-time speed display

### 📤 **Advanced Channel Forwarding**
- ✅ Auto-forward downloaded files to your channel
- ✅ Custom destination channel setup
- ✅ Admin verification
- ✅ Full permission checks

### 📝 **Smart Caption System**
- ✅ Custom captions with dynamic variables:
  - `{caption}` - Original file caption
  - `{filename}` - File name with suffix
  - `{IndexCount}` - Auto-incrementing counter
- ✅ Customizable caption templates

### 🎬 **Media Processing**
- ✅ Custom video thumbnails
- ✅ Custom PDF thumbnails
- ✅ Filename suffixes (copyright protection)
- ✅ Space-formatted suffixes: `Name @Suffix .mp4`
- ✅ **Send as Document/Media toggle** - Choose upload method
- ✅ **Word Replacement** - Auto replace/remove words

### 🏷️ **Content Filters**
Choose which file types to forward:
- ✅ Text
- ✅ Documents
- ✅ Videos
- ✅ Photos
- ✅ Audio
- ✅ Voice Messages
- ✅ Animations
- ✅ Stickers
- ✅ Polls

**All enabled by default** - Toggle on/off as needed!

### 🔒 **Force Subscription**
- ✅ Users must join @idfinderpro channel
- ✅ Automatic membership verification
- ✅ Join button for easy subscription

### 👨‍💻 **Admin Panel**
- ✅ Generate redeem codes (1-50 codes at once)
- ✅ Manage premium users
- ✅ View statistics
- ✅ Broadcast messages

### 🚀 **Performance Optimizations**
- ✅ Per-file download counting (accurate tracking)
- ✅ Batch size limits (10 free, 20,000 premium)
- ✅ Download timeout protection (10 minutes)
- ✅ Improved cancellation (<5 seconds)
- ✅ Multi-user file isolation (no conflicts)
- ✅ Automatic file cleanup on cancel/error

---

## 🚀 Quick Start

### **For Users:**

1. **Start the bot**
   ```
   /start
   ```

2. **Join channel** (Required)
   ```
   @idfinderpro
   ```

3. **Login**
   ```
   /login
   ```

4. **Send any Telegram post link**
   ```
   https://t.me/channel/123
   ```

5. **Get your content!** ✅

### **For Premium Features:**

```
/settings          # Configure forwarding
/premium           # Check pricing & upgrade
/redeem <code>     # Activate premium code
```

---

## 📋 Commands

### **Main Commands**
| Command | Description |
|---------|-------------|
| `/start` | Start bot & check status |
| `/help` | Interactive help guide |
| `/login` | Authenticate with Telegram |
| `/logout` | Logout from account |
| `/cancel` | Stop ongoing download |

### **Premium Commands**
| Command | Description |
|---------|-------------|
| `/premium` | View pricing & upgrade |
| `/redeem <code>` | Redeem premium code |

### **Advanced Features**
| Command | Description |
|---------|-------------|
| `/settings` | Configure forwarding settings |
| `/batch` | Batch download guide |

### **Admin Commands**
| Command | Description |
|---------|-------------|
| `/admin` | Admin panel |
| `/generate` | Generate redeem codes (1-50) |
| `/premiumlist` | Manage premium users |

---

## 💰 Premium Pricing

| Duration | INR | USDT (approx) | Benefits |
|----------|:---:|:-------------:|----------|
| **1 Day** | ₹10 | ~$0.12 | Unlimited downloads |
| **7 Days** | ₹40 | ~$0.48 | Unlimited downloads |
| **30 Days** | ₹100 | ~$1.20 | Unlimited downloads |

### **Payment Methods**
- ⭐ Telegram Stars (instant)
- 🇮🇳 UPI: scan the QR, send the UTR, Premium starts once the admin approves it
- 💰 Cryptocurrency through @CryptoBot (instant)
- 🌍 USD/USDT through the admin

**Support:** [@tataa_sumo](https://t.me/tataa_sumo)

## 🇮🇳 UPI payments with UTR check

1. **User:** /premium → plan → **🇮🇳 UPI · scan & pay**. The bot sends a QR for the exact amount, the UPI ID, copy buttons and a **📱 Pay with UPI app** button.
2. **User** pays, taps **✅ I've paid · send UTR** and sends the 12-digit UTR (UPI Ref No.).
3. **Admin** gets a card with the user, plan, amount and UTR: **✅ Approve** or **❌ Reject**.
   - Approve: the Premium days are added right away and the user gets a message.
   - Reject: pick a reason (wrong UTR, wrong amount, not received, already used) or write your own. The user sees it, with buttons to send the UTR again, pay again or contact 💬 Support.
4. `/upipending` (or the 🧾 button in /admin) lists the payments still waiting for a check.

Setup:
- `/addupi`: your UPI ID and receiver name.
- `WEB_URL`: your app's public address, e.g. `https://your-app.koyeb.app`, for the **Pay with UPI app** button. Telegram buttons can't open `upi://` links, so the button opens a small page on the bot's web server (`/upi`) that launches the UPI app. Koyeb, Render and Railway addresses are found automatically. Without it the button is hidden; the QR and UPI ID still work.
- The same UTR can't be used twice, and two admins can't approve the same payment twice.
- Some UPI apps limit payments opened from a link or QR to personal UPI IDs. A merchant/business UPI ID works best.

---

## 📥 How to Download

### **Public Channels**
```
https://t.me/channelname/123
```

### **Private Channels**
1. Send invite link:
   ```
   https://t.me/+InviteHash
   ```
2. Then send post link:
   ```
   https://t.me/c/123456789/100
   ```

### **From Bots**
```
https://t.me/b/botusername/4321
```

### **Batch Download (Multiple Files)**
```
https://t.me/channel/100-110
```
This downloads messages 100 to 110!

### **Examples**
```
📌 Download 10 files:
https://t.me/mychannel/1-10

📌 Download 50 files:
https://t.me/c/1234567890/500-550

📌 Download from private:
https://t.me/c/1234567890/1-100
```

---

## ⚙️ Configuration

### **Environment Variables**

Create a `.env` file or set these variables:

```env
BOT_TOKEN=your_bot_token_here
API_ID=your_api_id_here
API_HASH=your_api_hash_here
ADMINS=your_admin_user_id
DB_URI=your_mongodb_connection_string
DB_NAME=idfinderpro
FORCE_SUB_CHANNEL=idfinderpro
FORCE_SUB_CHANNEL_ID=-1002441460670
ERROR_MESSAGE=True
```

### **config.py Structure**

```python
# Bot Configuration
BOT_TOKEN = "your_token"
API_ID = 12345678
API_HASH = "your_hash"

# Database
DB_URI = "mongodb://localhost:27017"
DB_NAME = "idfinderpro"

# Admin
ADMINS = [123456789]

# Force Subscription
FORCE_SUB_CHANNEL = "idfinderpro"
FORCE_SUB_CHANNEL_ID = -1002441460670

# Error Messages
ERROR_MESSAGE = True
```

---

## 🗄️ Database Structure

### **User Collection**

```json
{
    "_id": "user_id",
    "name": "user_name",
    "session": "session_string",
    "is_premium": false,
    "premium_expiry": 1234567890,
    "downloads_today": 0,
    "last_download_date": "2025-11-02",
    "forward_destination": "channel_id",
    "custom_caption": "caption_template",
    "custom_thumbnail": "file_id",
    "filename_suffix": "@Suffix",
    "index_count": 0,
    "filter_text": true,
    "filter_document": true,
    "filter_video": true,
    "filter_photo": true,
    "filter_audio": true,
    "filter_voice": true,
    "filter_animation": true,
    "filter_sticker": true,
    "filter_poll": true,
    "send_as_document": false,
    "replace_caption_words": "find:replace",
    "replace_filename_words": "find:replace"
}
```

**Database:** MongoDB  
**Collections:** users

---

## 📦 Installation

### **1. Clone Repository**

```bash
git clone https://github.com/suryapaul01/save-restricted-bot.git
cd save-restricted-bot
```

### **2. Create Virtual Environment**

```bash
# Windows
python -m venv venv
venv\Scripts\activate

# Linux/Mac
python3 -m venv venv
source venv/bin/activate
```

### **3. Install Dependencies**

```bash
pip install -r requirements.txt
```

### **4. Configure Bot**

Edit `config.py` with your credentials:
- Get `BOT_TOKEN` from [@BotFather](https://t.me/botfather)
- Get `API_ID` and `API_HASH` from [my.telegram.org](https://my.telegram.org)
- Set `ADMINS` with your Telegram user ID
- Configure MongoDB connection string

### **5. Run Bot**

```bash
python bot.py
```

---

## 📂 Project Structure

```
save-restricted-bot/
├── bot.py                      # Main bot initialization
├── config.py                   # Configuration variables
├── requirements.txt            # Python dependencies
├── README.md                   # Documentation
│
├── database/
│   └── db.py                  # MongoDB operations
│
└── IdFinderPro/
    ├── start.py               # Main handlers & download logic
    ├── generate.py            # Login/Logout handlers
    ├── premium.py             # Premium system
    ├── settings.py            # Channel forwarding settings
    ├── broadcast.py           # Broadcast feature
    └── strings.py             # Help texts & messages
```

---

## 🔧 Technical Details

### **Built With**

- **[Pyrogram](https://docs.pyrogram.org/)** - MTProto API Client
- **[MongoDB](https://www.mongodb.com/)** - NoSQL Database
- **[Motor](https://motor.readthedocs.io/)** - Async MongoDB Driver
- **[Python 3.13+](https://www.python.org/)** - Programming Language

### **Architecture**

- **Async/Await** - Concurrent operations
- **Session-based Auth** - Secure authentication
- **Rate Limiting** - Prevent abuse
- **Premium System** - Tiered access
- **Force Subscription** - Channel enforcement
- **Auto Cleanup** - Storage management
- **Batch Processing** - Multiple downloads
- **Progress Tracking** - Real-time updates

### **Key Dependencies**

```txt
pyrogram==2.0.102
pymongo==4.6.0
motor==3.3.2
python-dotenv==1.0.0
```

---

## 🚀 Deployment

### **On VPS (Linux)**

```bash
# Install Python 3.13+
sudo apt update
sudo apt install python3 python3-pip

# Clone and setup
git clone https://github.com/suryapaul01/save-restricted-bot.git
cd save-restricted-bot
pip install -r requirements.txt

# Create systemd service
sudo nano /etc/systemd/system/idfinderpro.service
```

**Service file:**
```ini
[Unit]
Description=Restricted Content Download Bot
After=network.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/save-restricted-bot
ExecStart=/usr/bin/python3 /home/ubuntu/save-restricted-bot/bot.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable idfinderpro
sudo systemctl start idfinderpro
```

### **On Heroku/Koyeb**

1. Set environment variables
2. Use the included `Procfile` (`web: bash start.sh`). It runs the health-check web server and restarts the bot automatically if it stops
3. Set the platform's **health check path** to `/health`
4. Deploy using Git

### **Using Docker** (Optional)

Create `Dockerfile`:
```dockerfile
FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
CMD ["python", "bot.py"]
```

```bash
docker build -t idfinderpro .
docker run -e BOT_TOKEN="your_token" idfinderpro
```

---

## 🐛 Troubleshooting

### **SESSION_REVOKED Error**

If you get `SessionRevoked` error:

**On Linux/VPS:**
```bash
rm -f idfinderpro.session
rm -f idfinderpro.session-journal
python3 bot.py
```

**On Windows:**
```bash
del idfinderpro.session
del idfinderpro.session-journal
python bot.py
```

### **MongoDB Connection Error**

- Verify MongoDB is running
- Check connection string in `config.py`
- Ensure IP whitelist on MongoDB Atlas

### **Bot Not Responding**

1. Check if bot is running
2. Verify `BOT_TOKEN` is correct
3. Check logs for errors
4. Restart the bot

### **WinError 32: File in use**

This occurs on Windows with file operations. The bot now includes:
- Automatic retry logic
- Proper file handle cleanup
- Sleep delays for Windows file system

---

## 📊 Rate Limits

### **Daily Limits**

| User Type | Limit |
|-----------|:-----:|
| **Free Users** | 10 downloads/day, 10 files/batch |
| **Premium Users** | Unlimited downloads, 20,000 files/batch |

**Resets:** Daily at midnight (UTC)  
**Tracking:** Per user basis

### **API Limits**

- Telegram API: 30+ requests/second
- File upload: No limit (respects Telegram)
- Download speed: Network dependent

---

## 🔒 Security

- ✅ Secure session storage in MongoDB
- ✅ Admin-only commands protected
- ✅ Force subscription enforcement
- ✅ Rate limiting to prevent abuse
- ✅ Auto file cleanup
- ✅ Encrypted session data
- ✅ No plain-text credentials in code

---

## 💡 Tips & Best Practices

- **Login First** - Always use `/login` before downloading
- **Check Premium** - Use `/premium` to verify your limits
- **Join Channel** - @idfinderpro for updates and support
- **Small Batches** - Start with small ranges (1-10) to test
- **Use Settings** - Configure channel forwarding for automation
- **Read Help** - Use `/help` for interactive guide

---

## 📞 Support

- **Channel:** [@idfinderpro](https://t.me/idfinderpro)
- **Developer:** [@tataa_sumo](https://t.me/tataa_sumo)
- **GitHub:** [suryapaul01](https://github.com/suryapaul01)

---

## 📝 License

This project is for **educational purposes only**.

**Disclaimer:** Respect Telegram's Terms of Service and local laws.

---

## 🆕 Recent Updates

### **Version 3.0 (Current)**
- ✅ **Channel Forwarding** - Auto-upload with custom settings
- ✅ **Custom Captions** - Dynamic variable support
- ✅ **Smart Filters** - Choose file types to forward
- ✅ **Thumbnails** - Custom video/PDF thumbnails
- ✅ **Filename Suffix** - Copyright protection
- ✅ **Index Counting** - Auto-increment numbers
- ✅ **Horizontal Progress Bars** - Real-time speed display
- ✅ **Bulk Code Generation** - Generate up to 50 codes at once
- ✅ **Voice/Animation/Sticker Support** - Complete media coverage
- ✅ **Send as Document/Media Toggle** - Control upload type
- ✅ **Word Replacement** - Auto replace/remove words in captions/filenames
- ✅ **Unlimited Premium** - Changed from 1000/day to unlimited
- ✅ **Batch Size Limits** - 10 free, 20,000 premium
- ✅ **Download Timeout** - 10-minute protection against stuck downloads
- ✅ **Improved Cancellation** - Stops within 5 seconds
- ✅ **File Cleanup** - Auto-cleanup on cancel/error/timeout
- ✅ **Multi-user Isolation** - User-specific filenames prevent conflicts
- ✅ **Time-Until-Reset** - Shows when free users can download again

### **Version 2.0**
- Premium membership system
- Force subscription
- Rate limiting
- Admin panel
- Redeem code system

---

## 🙏 Credits

**Developer:** Surya Paul  
**Telegram:** [@tataa_sumo](https://t.me/tataa_sumo)  
**Channel:** [@idfinderpro](https://t.me/idfinderpro)

---

<div align="center">

**⭐ Star this repo if you find it useful!**

[GitHub Repository](https://github.com/suryapaul01/save-restricted-bot) • [Channel](https://t.me/idfinderpro) • [Developer](https://t.me/tataa_sumo)

</div>

## What's new: big files, rich UI and new settings

**Files up to 4 GB (Premium).** Free users can download files up to 2 GB (`FREE_MAX_FILE_MB`); Premium users and admins up to 4 GB. A free user who sends a bigger file gets a "💎 Get Premium" message, and the file doesn't count towards the daily limit. Telegram bots can upload at most 2 GB per file, so bigger files are sent in parts:
- **Videos**: cut into playable parts (Part 1/2, Part 2/2). This needs `ffmpeg`; the Dockerfile installs it.
- **Other files** (or when ffmpeg is missing): sent as `name.ext.001`, `name.ext.002`. The bot explains how to join them (7-Zip / ZArchiver, `copy /b` on Windows, `cat` on Linux/Mac).

The server needs free disk space of about the file size (parts are read straight from the downloaded file).

**Premium emoji.** Send the bot a message containing your premium emoji, reply to it with `/setemoji`, and every bot message uses them. `/emojis` lists the mapping, `/delemoji ✅` or `/delemoji all` removes it. Telegram only shows custom emoji from bots whose owner bought an extra username for the bot on Fragment. Without that, users see the normal emoji and nothing breaks.

**Also new:** `/status` command, a live progress bar with speed and ETA and a ⏹ Cancel button, one summary per batch (errors in a collapsible quote), reactions on your link, celebration effects, copy-to-clipboard buttons for UPI ID, amount and invoice ID, and admin-only command menus.

### New environment variables (all optional)

| Variable | Default | Meaning |
|---|---|---|
| `MAX_DOWNLOAD_MB` | `4000` | Largest file the bot will download (Premium) |
| `FREE_MAX_FILE_MB` | `2000` | Largest file for free users; bigger files need Premium |
| `SPLIT_PART_MB` | `1990` | Size of each part for files over 2 GB |
| `MAX_CONCURRENT_JOBS` | `5` | Batches running at the same time (the rest wait in a queue) |
| `PREMIUM_EMOJI` | `true` | Use the premium emoji mapped with `/setemoji` |
| `MESSAGE_EFFECTS` | `true` | 🎉 effects on login, premium and finished batches |
| `REACTIONS` | `true` | 👀 / 👍 reactions on the user's link |
| `ERROR_MESSAGE` | `true` | Show error details to users (`false` hides them) |
| `FORCE_SUB_CHANNEL` | `idfinderpro` | Fallback force-sub channel username |
| `DEVELOPER_URL` / `SUPPORT_HANDLE` | `https://t.me/tataa_sumo` / `@tataa_sumo` | Links shown in the bot |
| `WEB_URL` | auto on Koyeb/Render/Railway | Public address of the app, for the **Pay with UPI app** button |

The Crypto Pay webhook now **requires** `CRYPTO_PAY_API_TOKEN`. Without it, payment notifications are rejected.

## Self-healing: no more manual redeploys

The bot restarts itself, usually within 10 seconds, when:

| Situation | What happens |
|---|---|
| The bot freezes (stops responding) for 3 minutes | The watchdog restarts it |
| Telegram stops answering for about 4–5 minutes | Restart with fresh connections |
| Every `AUTO_RESTART_HOURS` (default 12h) | Refresh restart, **only while no download is running** |
| The bot crashes | `start.sh` (Docker/Heroku/Koyeb) or systemd (VPS) starts it again |
| The admin sends `/restart` | Restart now, or "when downloads finish" |

After a restart, interrupted batches **continue by themselves** from the post they stopped at (progress is saved in MongoDB after every post), and the admin is told the reason. A batch that keeps crashing the bot is stopped after 3 restarts. `/ping` shows uptime, response time and the watchdog status.

`/health` returns **503** when the bot hasn't checked in for 10 minutes. With your platform's health check set to `/health` (Koyeb, Render, Railway), the platform restarts the whole container as a last resort.

| Variable | Default | Meaning |
|---|---|---|
| `WATCHDOG` | `true` | Restart on freeze / lost connection |
| `AUTO_RESTART_HOURS` | `12` | Refresh restart interval while idle (`0` = off) |

## Advanced features

### Batches survive restarts
Each batch saves its position in the `jobs` collection after every post. When the bot starts again it continues the batch, deletes the old progress message and tells the user "Continuing your batch from post N". The post that was in progress isn't counted twice against the daily limit.

### Albums stay albums
An option in /settings (**🖼 Albums**, off by default). When a user turns it on, posts inside a range that were sent together (up to 10 photos, videos, files or songs) are sent back as one album. When it's off, every post arrives on its own. An album counts as **one** download. A single link to one post of an album sends only that post. Album items over 2 GB are sent separately in parts.

### Several upload destinations and forum topics
`/destinations` (or /settings → 📤 Upload Destination): add channels or groups by `@username`, `-100…` ID, a post link, or a forwarded message. For a forum group, send the topic link (open topic → ⋮ → Copy link) or pick a topic from the list. **🧪 Send test** checks every destination. Free users get 1 destination, Premium users 5. The user must be an admin of the channel (or a member of the group), so nobody can post into someone else's channel. Old single destinations are migrated automatically.

### Supergroups and comments
Public and private supergroup links work like channel links (`t.me/group/123`, `t.me/c/123456/789`, topic links `t.me/c/123456/TOPIC/MSG`). If the bot gets an empty message for a public group post, the user's account is tried before the post is skipped. Comment links `t.me/channel/123?comment=456` are read from the channel's discussion group. Basic (non-super) groups have no message links in Telegram, so they can't be downloaded by link.

### Telegram Stars
/premium → plan → **⭐ Telegram Stars**: users pay inside Telegram and Premium starts instantly, in any country. **🔁 Monthly auto-renew** creates a Stars subscription: Telegram charges the user every 30 days and each payment adds 30 days. Users manage it with `/subscription`. Every payment is stored once by its charge id, so a repeated update never adds days twice. Admins can refund with `/refund CHARGE_ID` (the id is in the payment report sent to the log channel), which also removes the days. Stars prices are set in `/globalconfig → Pricing`.

### Auto-sync (Premium)
`/sync` → ➕ New auto-sync → send the source channel/group → choose a destination (or this chat). Every `SYNC_INTERVAL_MINUTES` the bot reads new posts with the user's logged-in account and copies them using the normal download engine (protected content, albums, big files and caption settings all work). Syncs pause with a message if the account loses access or Premium ends; resuming only copies posts from that moment on.

### Expiry reminders
A day before Premium ends, users get "⏰ Your Premium ends tomorrow — renew 💎" with one-tap Stars renew buttons, and a second message when it has ended. Users with an active Stars subscription aren't reminded.

### Better broadcasts
Reply `/broadcast` to any message. The panel shows a preview and lets you add URL buttons (`Text - https://link`, one row per line, `|` between buttons), pin the message in every chat, send silently, **send now** with a live progress bar and ⏹ Stop button, or **schedule** it (`+2h`, `18:30`, `tomorrow 9:00`, `2026-12-25 10:00`). `/broadcasts` lists scheduled ones. Scheduled and interrupted broadcasts survive restarts and continue where they stopped. Banned users are skipped; users who blocked the bot are counted but no longer deleted from the database. Keep the original message until a scheduled broadcast has been sent.

### Database backup (manual)
`/backup` (admin) sends a `.zip` with every collection (MongoDB Extended JSON) to you; `/backup sessions` also includes login sessions. Sessions are **not** included by default, because anyone with them can use those Telegram accounts. Restore: unzip, then `mongoimport --uri "MONGO_URI/DB_NAME" --collection users --file users.json` for each file.

| Variable | Default | Meaning |
|---|---|---|
| `MAX_DESTINATIONS_FREE` / `MAX_DESTINATIONS_PREMIUM` | `1` / `5` | Upload destinations per user |
| `SYNC_INTERVAL_MINUTES` | `5` | How often auto-sync checks for new posts |
| `MAX_SYNCS_PER_USER` | `3` | Auto-syncs per Premium user |
| `MAX_CONCURRENT_SYNCS` | `2` | Sync passes running at the same time |
| `EXPIRY_REMINDERS` | `true` | Premium expiry reminders |
| `TZ_OFFSET_MINUTES` | `330` | The bot's time zone (330 = India, IST): daily limits and token bonuses reset at its midnight, and every date shown to users, broadcast schedules and backup names use it |

## Growth & security features

### Stories
Send a story link: `https://t.me/username/s/12`, or a range `.../s/10-15`. Stories are read with the user's logged-in account (bots can't open stories), so it needs `/login` and the account must be able to see the story. Expired or hidden stories are skipped and don't use the daily limit.

### Download queue with Premium priority
Links sent while a download is running are no longer refused: they wait in line (saved in MongoDB, so they survive restarts) and start one after another by themselves. `/queue` shows them in a table and lets users remove one or clear all. Free users can queue `QUEUE_FREE` links, Premium users `QUEUE_PREMIUM`. When every download slot is busy, Premium batches get the next free slot before free ones.

### Invite friends, earn Premium (`/refer`)
Every user has an invite link (`t.me/YOURBOT?start=ref_ID`). Every `referral_target` new users who start the bot with it give the inviter `referral_days` days of Premium (set both in `/rewards`; `0` days turns rewards off). Only brand-new users count and nobody can be invited twice. Inviters get a message with a progress bar for every invite. "🏆 Top inviters" shows a leaderboard.

### Gift Premium days (`/gift USER_ID DAYS`)
Premium users can move some of their remaining days to someone who has started the bot, after a confirmation. Lifetime Premium can't be split. The admin can gift days for free.

### Shortlink tokens for free users (`/token`)
Optional ad income: a free user opens your shortlink, comes back through it, and gets `token_bonus` extra downloads for the rest of the day (once per day). Set it up in `/rewards`: the shortener's domain (any AdLinkFly-style site such as gplinks.com or shrinkme.io: `https://DOMAIN/api?api=KEY&url=URL`), your API key (the bot deletes your message with the key), then turn the token ON. "🧪 Test shortener" checks your settings. The "Daily limit reached" message shows the token, invite and Premium buttons.

### Encrypted login sessions
Users' sessions are stored encrypted (AES-256-GCM), so a leaked database alone doesn't give access to anyone's Telegram account. Sessions saved before this update are encrypted automatically on startup. The key comes from `SESSION_SECRET`, or from `API_HASH` + the bot's id when it isn't set. **Changing it logs everyone out** (they just `/login` again). Needs the `cryptography` package (in `requirements.txt`).

### New look
Home, status, Premium, plans, settings, queue, admin panel, statistics and batch summaries were redesigned with quotes and monospace tables. The premium emoji in `assets/premium_emojis.json` are used everywhere by default (`/setemoji` still overrides any of them).

| Variable | Default | Meaning |
|---|---|---|
| `QUEUE_FREE` / `QUEUE_PREMIUM` | `3` / `10` | Links that can wait in a user's queue |
| `SESSION_SECRET` | (API_HASH + bot id) | Key for encrypting login sessions. Set it once and never change it |
| `PREMIUM_EMOJI_FILE` | `assets/premium_emojis.json` | Built-in premium emoji ids |

New commands: `/queue`, `/refer`, `/gift`, `/token` (users), `/rewards` (admin).
