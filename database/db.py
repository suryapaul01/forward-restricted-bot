import motor.motor_asyncio
from config import DB_NAME, DB_URI
from utils.clock import today_str

class Database:
    
    def __init__(self, uri, database_name):
        self._client = motor.motor_asyncio.AsyncIOMotorClient(uri)
        self.db = self._client[database_name]
        self.col = self.db.users

    def new_user(self, id, name):
        return dict(
            id = id,
            name = name,
            session = None,
            is_premium = False,
            premium_expiry = None,
            downloads_today = 0,
            last_download_date = None,
            # Forward settings
            forward_destination = None,  # Channel ID for forwarding
            custom_caption = None,  # Custom caption template
            custom_thumbnail = None,  # File ID of custom thumbnail
            filename_suffix = None,  # Suffix for filename
            index_count = 0,  # Counter for {IndexCount} variable
            # Send as document toggle
            send_as_document = False,  # If True, send videos/photos/audio as documents
            keep_albums = False,  # If True, grouped posts are sent back as one album
            # Replace words settings
            replace_caption_words = None,  # Pattern: "find1:change1|find2:change2"
            replace_filename_words = None,  # Pattern: "find1:change1|find2:change2"
            # File type filters (all enabled by default)
            filter_text = True,
            filter_document = True,
            filter_video = True,
            filter_photo = True,
            filter_audio = True,
            filter_voice = True,
            filter_animation = True,
            filter_sticker = True,
            filter_poll = True
        )
    
    async def add_user(self, id, name):
        user = self.new_user(id, name)
        await self.col.insert_one(user)
    
    async def is_user_exist(self, id):
        user = await self.col.find_one({'id':int(id)})
        return bool(user)
    
    async def total_users_count(self):
        # Users the bot can't reach (blocked it / deleted account) aren't counted
        return await self.col.count_documents({'unreachable': {'$ne': True}})

    async def get_all_users(self):
        return self.col.find({})

    async def delete_user(self, user_id):
        await self.col.delete_many({'id': int(user_id)})

    async def remove_unreachable_user(self, user_id):
        """A broadcast couldn't reach this user (blocked the bot / deleted account).
        Free users are removed from the list. Users with active Premium are kept,
        so a paid plan isn't lost, but hidden from the count and broadcasts.
        Returns 'removed' or 'hidden'."""
        import time
        uid = int(user_id)
        await self.db.removed_users.update_one({'_id': uid}, {'$set': {'at': time.time()}}, upsert=True)
        if await self.is_premium(uid):
            await self.col.update_one({'id': uid}, {'$set': {'unreachable': True}})
            return 'hidden'
        await self.delete_user(uid)
        return 'removed'

    async def mark_reachable(self, user_id):
        """The user is back (/start): count them and send broadcasts again."""
        await self.col.update_one({'id': int(user_id), 'unreachable': True}, {'$unset': {'unreachable': ''}})

    async def was_removed(self, user_id):
        """True if a broadcast removed this user before (no second referral reward)."""
        return bool(await self.db.removed_users.find_one({'_id': int(user_id)}))

    async def set_session(self, id, session):
        from utils.secure import encrypt
        await self.col.update_one({'id': int(id)}, {'$set': {'session': encrypt(session)}})

    async def get_session(self, id):
        """The user's session string (decrypted), or None if not logged in."""
        from utils.secure import decrypt
        user = await self.col.find_one({'id': int(id)}, {'session': 1})
        return decrypt(user.get('session')) if user else None

    async def encrypt_old_sessions(self):
        """Encrypt sessions saved before encryption existed. Returns how many."""
        from utils.secure import AVAILABLE, PREFIX, encrypt
        if not AVAILABLE:
            return 0
        count = 0
        async for user in self.col.find({'session': {'$type': 'string', '$not': {'$regex': f'^{PREFIX}'}}},
                                        {'id': 1, 'session': 1}):
            if user.get('session'):
                await self.col.update_one({'_id': user['_id']}, {'$set': {'session': encrypt(user['session'])}})
                count += 1
        return count
    
    # Premium membership methods
    async def set_premium(self, user_id, is_premium, expiry_timestamp=None):
        """Set premium status for user"""
        await self.col.update_one(
            {'id': int(user_id)},
            {'$set': {'is_premium': is_premium, 'premium_expiry': expiry_timestamp}}
        )
    
    async def is_premium(self, user_id):
        """Check if user is premium"""
        import time
        user = await self.col.find_one({'id': int(user_id)})
        if not user:
            return False
        
        if user.get('is_premium'):
            expiry = user.get('premium_expiry')
            if expiry is None or expiry > time.time():
                return True
            else:
                # Expired, remove premium (remember when, for the "expired" notice)
                await self.col.update_one({'id': int(user_id)}, {'$set': {
                    'is_premium': False, 'premium_expiry': None, 'premium_expired_at': expiry}})
                return False
        return False
    
    async def get_all_premium_users(self):
        """Get all premium users"""
        import time
        cursor = self.col.find({'is_premium': True})
        premium_users = []
        async for user in cursor:
            if user.get('premium_expiry') is None or user.get('premium_expiry') > time.time():
                premium_users.append(user)
        return premium_users
    
    async def extend_premium(self, user_id, days):
        """Add `days` of premium. Extends an active plan, otherwise starts from now.
        Returns the new expiry timestamp."""
        import time
        user = await self.col.find_one({'id': int(user_id)})
        if not user:
            await self.add_user(int(user_id), "User")
        now = time.time()
        current = user.get('premium_expiry') if user else None
        active = bool(user and user.get('is_premium') and current and current > now)
        expiry = (current if active else now) + int(days) * 86400
        await self.col.update_one(
            {'id': int(user_id)},
            {'$set': {'is_premium': True, 'premium_expiry': expiry},
             '$unset': {'expiry_reminded': '', 'expired_notified': '', 'premium_expired_at': ''}},
            upsert=False
        )
        return expiry

    # Download tracking for rate limiting
    async def get_daily_limit(self, user_id):
        """Daily download limit for this user (from /globalconfig), plus today's
        bonus downloads (shortlink token)."""
        if await self.is_premium(user_id):
            return int(await self.get_global_setting('premium_daily_limit', 999999))
        return int(await self.get_global_setting('free_daily_limit', 10)) + await self.get_bonus_today(user_id)

    # ------------------------------------------------------------------
    # Rewards: bonus downloads, referrals
    # ------------------------------------------------------------------
    async def get_bonus_today(self, user_id):
        from datetime import date
        user = await self.col.find_one({'id': int(user_id)}, {'bonus_date': 1, 'bonus_downloads': 1})
        if user and user.get('bonus_date') == today_str():
            return int(user.get('bonus_downloads') or 0)
        return 0

    async def add_bonus_today(self, user_id, amount):
        """Extra downloads for today only. Returns today's bonus total."""
        from datetime import date
        today = today_str()
        uid = int(user_id)
        await self.col.update_one({'id': uid, 'bonus_date': {'$ne': today}},
                                  {'$set': {'bonus_date': today, 'bonus_downloads': 0}})
        user = await self.col.find_one_and_update(
            {'id': uid}, {'$inc': {'bonus_downloads': int(amount)}}, return_document=True)
        return int((user or {}).get('bonus_downloads') or 0)

    async def add_referral(self, user_id, referrer_id):
        """Link a new user to whoever invited them. Returns the referrer's new
        referral count, or None if it doesn't count (self, unknown, already set)."""
        uid, ref = int(user_id), int(referrer_id)
        if uid == ref or not await self.is_user_exist(ref):
            return None
        result = await self.col.update_one({'id': uid, 'referred_by': None}, {'$set': {'referred_by': ref}})
        if not result.modified_count:
            return None
        user = await self.col.find_one_and_update(
            {'id': ref}, {'$inc': {'referrals': 1}}, return_document=True)
        return int(user.get('referrals') or 0)

    async def referral_stats(self, user_id):
        user = await self.col.find_one({'id': int(user_id)},
                                       {'referrals': 1, 'referral_days_earned': 1}) or {}
        return int(user.get('referrals') or 0), int(user.get('referral_days_earned') or 0)

    async def top_referrers(self, limit=10):
        cursor = self.col.find({'referrals': {'$gt': 0}}, {'id': 1, 'name': 1, 'referrals': 1}) \
            .sort('referrals', -1).limit(limit)
        return [u async for u in cursor]

    async def get_user(self, user_id):
        return await self.col.find_one({'id': int(user_id)})

    # Shortlink tokens
    async def create_token(self, token, user_id):
        import time
        await self.db.tokens.insert_one({'_id': token, 'user_id': int(user_id), 'created': time.time(), 'used': False})

    async def use_token(self, token, user_id, max_age):
        """Mark a token used. Returns the token doc, or None if invalid / used / expired."""
        import time
        return await self.db.tokens.find_one_and_update(
            {'_id': token, 'user_id': int(user_id), 'used': False, 'created': {'$gt': time.time() - max_age}},
            {'$set': {'used': True, 'used_at': time.time()}})

    async def reserve_download(self, user_id, limit):
        """Atomically take one download slot for today.
        Returns True if allowed, False if the daily limit is reached."""
        from datetime import date
        today = today_str()
        uid = int(user_id)
        # New day -> reset the counter
        await self.col.update_one(
            {'id': uid, 'last_download_date': {'$ne': today}},
            {'$set': {'downloads_today': 0, 'last_download_date': today}}
        )
        result = await self.col.find_one_and_update(
            {'id': uid, 'last_download_date': today, 'downloads_today': {'$lt': int(limit)}},
            {'$inc': {'downloads_today': 1}}
        )
        return result is not None

    async def refund_download(self, user_id):
        """Give back a slot taken by reserve_download (file failed or was skipped)."""
        await self.col.update_one(
            {'id': int(user_id), 'downloads_today': {'$gt': 0}},
            {'$inc': {'downloads_today': -1}}
        )

    async def check_and_update_downloads(self, user_id):
        """Backward compatible wrapper: take one slot using the configured limit."""
        limit = await self.get_daily_limit(user_id)
        return await self.reserve_download(user_id, limit)
    
    async def get_download_count(self, user_id):
        """Get today's download count"""
        from datetime import date
        user = await self.col.find_one({'id': int(user_id)})
        if not user:
            return 0
        
        today = today_str()
        if user.get('last_download_date') == today:
            return user.get('downloads_today', 0)
        return 0
    
    # Forward settings methods
    async def set_forward_destination(self, user_id, channel_id):
        """Set forward destination channel"""
        await self.col.update_one(
            {'id': int(user_id)},
            {'$set': {'forward_destination': channel_id}}
        )
    
    async def get_forward_destination(self, user_id):
        """Get forward destination channel"""
        user = await self.col.find_one({'id': int(user_id)})
        return user.get('forward_destination') if user else None
    
    async def set_custom_caption(self, user_id, caption):
        """Set custom caption template"""
        await self.col.update_one(
            {'id': int(user_id)},
            {'$set': {'custom_caption': caption}}
        )
    
    async def get_custom_caption(self, user_id):
        """Get custom caption template"""
        user = await self.col.find_one({'id': int(user_id)})
        return user.get('custom_caption') if user else None
    
    async def set_custom_thumbnail(self, user_id, file_id):
        """Set custom thumbnail file ID"""
        await self.col.update_one(
            {'id': int(user_id)},
            {'$set': {'custom_thumbnail': file_id}}
        )
    
    async def get_custom_thumbnail(self, user_id):
        """Get custom thumbnail file ID"""
        user = await self.col.find_one({'id': int(user_id)})
        return user.get('custom_thumbnail') if user else None
    
    async def set_filename_suffix(self, user_id, suffix):
        """Set filename suffix"""
        await self.col.update_one(
            {'id': int(user_id)},
            {'$set': {'filename_suffix': suffix}}
        )
    
    async def get_filename_suffix(self, user_id):
        """Get filename suffix"""
        user = await self.col.find_one({'id': int(user_id)})
        return user.get('filename_suffix') if user else None
    
    async def increment_index_count(self, user_id):
        """Get current index count and increment for next use"""
        # Get current value first
        user = await self.col.find_one({'id': int(user_id)})
        current_count = user.get('index_count', 0) if user else 0
        
        # Increment for next time
        await self.col.update_one(
            {'id': int(user_id)},
            {'$inc': {'index_count': 1}}
        )
        
        return current_count
    
    async def reset_index_count(self, user_id):
        """Reset index count to 0"""
        await self.col.update_one(
            {'id': int(user_id)},
            {'$set': {'index_count': 0}}
        )
    
    async def set_index_count(self, user_id, count):
        """Set index count to specific number"""
        await self.col.update_one(
            {'id': int(user_id)},
            {'$set': {'index_count': int(count)}}
        )
    
    async def get_index_count(self, user_id):
        """Get current index count"""
        user = await self.col.find_one({'id': int(user_id)})
        return user.get('index_count', 0) if user else 0
    
    async def get_user_settings(self, user_id):
        """Get all user settings"""
        user = await self.col.find_one({'id': int(user_id)})
        if not user:
            return None
        return {
            'forward_destination': user.get('forward_destination'),
            'forward_destinations': self._destinations_of(user),
            'keep_albums': bool(user.get('keep_albums', False)),
            'custom_caption': user.get('custom_caption'),
            'custom_thumbnail': user.get('custom_thumbnail'),
            'filename_suffix': user.get('filename_suffix'),
            'index_count': user.get('index_count', 0),
            # Replace words settings
            'replace_caption_words': user.get('replace_caption_words'),
            'replace_filename_words': user.get('replace_filename_words'),
            # File type filters
            'filter_text': user.get('filter_text', True),
            'filter_document': user.get('filter_document', True),
            'filter_video': user.get('filter_video', True),
            'filter_photo': user.get('filter_photo', True),
            'filter_audio': user.get('filter_audio', True),
            'filter_voice': user.get('filter_voice', True),
            'filter_animation': user.get('filter_animation', True),
            'filter_sticker': user.get('filter_sticker', True),
            'filter_poll': user.get('filter_poll', True)
        }
    
    # Filter methods
    async def toggle_filter(self, user_id, filter_name):
        """Toggle a file type filter on/off"""
        user = await self.col.find_one({'id': int(user_id)})
        if not user:
            return False
        
        current_value = user.get(filter_name, True)
        new_value = not current_value
        
        await self.col.update_one(
            {'id': int(user_id)},
            {'$set': {filter_name: new_value}}
        )
        return new_value
    
    async def get_filter_status(self, user_id, filter_name):
        """Get status of a specific filter"""
        user = await self.col.find_one({'id': int(user_id)})
        if not user:
            return True  # Default enabled
        return user.get(filter_name, True)
    
    # Send as document toggle methods
    async def toggle_send_as_document(self, user_id):
        """Toggle send as document setting"""
        user = await self.col.find_one({'id': int(user_id)})
        if not user:
            return False
        
        current_value = user.get('send_as_document', False)
        new_value = not current_value
        
        await self.col.update_one(
            {'id': int(user_id)},
            {'$set': {'send_as_document': new_value}}
        )
        return new_value
    
    async def toggle_keep_albums(self, user_id):
        """Turn 'send albums as albums' on/off. Returns the new value (default off)."""
        user = await self.col.find_one({'id': int(user_id)})
        new_value = not bool((user or {}).get('keep_albums', False))
        await self.col.update_one({'id': int(user_id)}, {'$set': {'keep_albums': new_value}})
        return new_value

    async def get_send_as_document(self, user_id):
        """Get send as document status"""
        user = await self.col.find_one({'id': int(user_id)})
        if not user:
            return False  # Default to media
        return user.get('send_as_document', False)
    
    # Replace words methods
    async def set_replace_caption_words(self, user_id, pattern):
        """Set caption word replacement pattern"""
        await self.col.update_one(
            {'id': int(user_id)},
            {'$set': {'replace_caption_words': pattern}}
        )
    
    async def get_replace_caption_words(self, user_id):
        """Get caption word replacement pattern"""
        user = await self.col.find_one({'id': int(user_id)})
        return user.get('replace_caption_words') if user else None
    
    async def set_replace_filename_words(self, user_id, pattern):
        """Set filename word replacement pattern"""
        await self.col.update_one(
            {'id': int(user_id)},
            {'$set': {'replace_filename_words': pattern}}
        )
    
    async def get_replace_filename_words(self, user_id):
        """Get filename word replacement pattern"""
        user = await self.col.find_one({'id': int(user_id)})
        return user.get('replace_filename_words') if user else None
    
    # Global settings methods
    async def get_global_setting(self, key, default=None):
        """Get a global setting value"""
        settings_col = self.db.global_settings
        setting = await settings_col.find_one({'key': key})
        return setting.get('value') if setting else default
    
    async def set_global_setting(self, key, value):
        """Set a global setting value"""
        settings_col = self.db.global_settings
        await settings_col.update_one(
            {'key': key},
            {'$set': {'key': key, 'value': value}},
            upsert=True
        )
    
    async def get_all_global_settings(self):
        """Get all global settings as a dictionary"""
        settings_col = self.db.global_settings
        cursor = settings_col.find({})
        settings = {}
        async for setting in cursor:
            settings[setting['key']] = setting['value']
        return settings
    
    async def init_global_settings(self):
        """Initialize global settings with defaults if not exist"""
        defaults = {
            'pricing_1day': 10,
            'pricing_7day': 40,
            'pricing_30day': 100,
            'pricing_1day_usd': 0.15,
            'pricing_7day_usd': 0.50,
            'pricing_30day_usd': 1.20,
            'pricing_1day_stars': 15,
            'pricing_7day_stars': 50,
            'pricing_30day_stars': 120,
            'pricing_sub_stars': 100,
            'admin_telegram_handle': '@tataa_sumo',
            'help_footer': 'For support, contact admin',
            'free_daily_limit': 10,
            'premium_daily_limit': 999999,
            'referral_target': 5,        # invites needed for one reward
            'referral_days': 1,          # Premium days per reward
            'token_enabled': False,      # shortlink tokens for free users
            'token_bonus': 10,           # extra downloads per token (today only)
            'shortlink_url': '',         # e.g. gplinks.com (AdLinkFly-style API)
            'shortlink_api': ''
        }
        
        for key, value in defaults.items():
            existing = await self.get_global_setting(key)
            if existing is None:
                await self.set_global_setting(key, value)
    
    # Force subscribe channels methods
    async def get_force_sub_channels(self):
        """Get all force subscribe channels"""
        channels_col = self.db.force_sub_channels
        channel_doc = await channels_col.find_one({'_id': 'channels'})
        return channel_doc.get('channels', []) if channel_doc else []
    
    async def add_force_sub_channel(self, channel_id, channel_username=None):
        """Add a force subscribe channel (max 4)"""
        channels = await self.get_force_sub_channels()
        
        if len(channels) >= 4:
            return False, "Maximum 4 channels allowed"
        
        # Check if already exists
        for ch in channels:
            if ch['id'] == channel_id:
                return False, "Channel already added"
        
        channels.append({
            'id': int(channel_id),
            'username': channel_username
        })
        
        channels_col = self.db.force_sub_channels
        await channels_col.update_one(
            {'_id': 'channels'},
            {'$set': {'channels': channels}},
            upsert=True
        )
        return True, "Channel added successfully"
    
    async def remove_force_sub_channel(self, channel_id):
        """Remove a force subscribe channel"""
        channels = await self.get_force_sub_channels()
        channels = [ch for ch in channels if ch['id'] != int(channel_id)]
        
        channels_col = self.db.force_sub_channels
        await channels_col.update_one(
            {'_id': 'channels'},
            {'$set': {'channels': channels}},
            upsert=True
        )
        return True
    
    # UPI payment details methods
    async def get_upi_details(self):
        """Get UPI payment details"""
        upi_col = self.db.upi_details
        upi = await upi_col.find_one({'_id': 'upi'})
        return {
            'upi_id': upi.get('upi_id') if upi else None,
            'receiver_name': upi.get('receiver_name') if upi else None,
            'qr_file_id': upi.get('qr_file_id') if upi else None
        }
    
    async def set_upi_id(self, upi_id):
        """Set UPI ID"""
        upi_col = self.db.upi_details
        await upi_col.update_one(
            {'_id': 'upi'},
            {'$set': {'upi_id': upi_id}},
            upsert=True
        )
    
    async def set_receiver_name(self, receiver_name):
        """Set receiver name for UPI"""
        upi_col = self.db.upi_details
        await upi_col.update_one(
            {'_id': 'upi'},
            {'$set': {'receiver_name': receiver_name}},
            upsert=True
        )
    
    async def set_upi_qr(self, qr_file_id):
        """Set UPI QR code file ID (for static QR - optional)"""
        upi_col = self.db.upi_details
        await upi_col.update_one(
            {'_id': 'upi'},
            {'$set': {'qr_file_id': qr_file_id}},
            upsert=True
        )
    
    async def clear_upi_details(self):
        """Clear all UPI details"""
        upi_col = self.db.upi_details
        await upi_col.delete_one({'_id': 'upi'})
    
    # Banned users methods
    async def ban_user(self, user_id, reason=None):
        """Ban a user from using the bot"""
        import time
        banned_col = self.db.banned_users
        await banned_col.update_one(
            {'user_id': int(user_id)},
            {'$set': {
                'user_id': int(user_id),
                'reason': reason,
                'banned_at': time.time()
            }},
            upsert=True
        )
    
    async def unban_user(self, user_id):
        """Unban a user"""
        banned_col = self.db.banned_users
        result = await banned_col.delete_one({'user_id': int(user_id)})
        return result.deleted_count > 0
    
    async def is_banned(self, user_id):
        """Check if user is banned"""
        banned_col = self.db.banned_users
        banned = await banned_col.find_one({'user_id': int(user_id)})
        return banned is not None
    
    async def get_ban_info(self, user_id):
        """Get ban info for a user"""
        banned_col = self.db.banned_users
        return await banned_col.find_one({'user_id': int(user_id)})
    
    async def get_all_banned_users(self):
        """Get all banned users"""
        banned_col = self.db.banned_users
        cursor = banned_col.find({})
        banned_users = []
        async for user in cursor:
            banned_users.append(user)
        return banned_users
    
    # Crypto payment methods
    async def create_crypto_invoice(self, invoice_id, user_id, plan, amount, asset, pay_url):
        """Store a crypto payment invoice"""
        import time
        crypto_col = self.db.crypto_payments
        await crypto_col.insert_one({
            'invoice_id': invoice_id,
            'user_id': int(user_id),
            'plan': plan,
            'amount': float(amount),
            'asset': asset,
            'pay_url': pay_url,
            'status': 'pending',
            'created_at': time.time()
        })
    
    async def get_crypto_invoice(self, invoice_id):
        """Get crypto invoice by ID"""
        crypto_col = self.db.crypto_payments
        return await crypto_col.find_one({'invoice_id': invoice_id})
    
    async def update_crypto_invoice_status(self, invoice_id, status, paid_at=None):
        """Update crypto invoice status"""
        crypto_col = self.db.crypto_payments
        update_data = {'status': status}
        if paid_at:
            update_data['paid_at'] = paid_at
        await crypto_col.update_one(
            {'invoice_id': invoice_id},
            {'$set': update_data}
        )
    
    async def claim_crypto_invoice(self, invoice_id):
        """Atomically mark a pending invoice as paid.
        Returns the invoice document the first time, None if it was already
        processed (prevents giving premium twice for one payment)."""
        import time
        crypto_col = self.db.crypto_payments
        return await crypto_col.find_one_and_update(
            {'invoice_id': invoice_id, 'status': {'$in': ['pending', 'expired']}},
            {'$set': {'status': 'paid', 'paid_at': time.time()}}
        )

    # Redeem codes (stored in DB so they survive restarts)
    async def add_redeem_code(self, code, days, generated_by):
        import time
        await self.db.redeem_codes.insert_one({
            'code': code,
            'days': int(days),
            'generated_by': int(generated_by),
            'generated_at': time.time()
        })

    async def use_redeem_code(self, code):
        """Atomically consume a code. Returns its document or None if invalid/used."""
        return await self.db.redeem_codes.find_one_and_delete({'code': code})

    async def count_redeem_codes(self):
        return await self.db.redeem_codes.count_documents({})

    # Premium (custom) emoji map: {"🔥": "5123...", ...}
    async def get_custom_emoji_map(self):
        value = await self.get_global_setting('custom_emoji_map', {})
        return value if isinstance(value, dict) else {}

    async def set_custom_emoji_map(self, mapping):
        await self.set_global_setting('custom_emoji_map', dict(mapping))

    async def get_pending_crypto_invoices(self, user_id):
        """Get pending crypto invoices for a user"""
        crypto_col = self.db.crypto_payments
        cursor = crypto_col.find({'user_id': int(user_id), 'status': 'pending'})
        invoices = []
        async for inv in cursor:
            invoices.append(inv)
        return invoices

    # ------------------------------------------------------------------
    # Upload destinations (several channels / groups, optional forum topic)
    # Stored as forward_destinations: [{"id", "title", "topic_id", "topic_title"}]
    # The old single forward_destination field is migrated on read.
    # ------------------------------------------------------------------
    @staticmethod
    def _destinations_of(user):
        dests = user.get('forward_destinations')
        if dests is None:
            old = user.get('forward_destination')
            dests = [{'id': old, 'title': str(old), 'topic_id': None}] if old else []
        return dests

    async def get_destinations(self, user_id):
        user = await self.col.find_one({'id': int(user_id)})
        return self._destinations_of(user) if user else []

    async def set_destinations(self, user_id, dests):
        await self.col.update_one(
            {'id': int(user_id)},
            {'$set': {'forward_destinations': dests,
                      'forward_destination': dests[0]['id'] if dests else None}})

    # ------------------------------------------------------------------
    # Batches that survive restarts
    # ------------------------------------------------------------------
    async def save_job(self, job_id, data):
        await self.db.jobs.update_one({'_id': job_id}, {'$set': data}, upsert=True)

    async def delete_job(self, job_id):
        await self.db.jobs.delete_one({'_id': job_id})

    async def get_saved_jobs(self):
        return [j async for j in self.db.jobs.find({})]

    # ------------------------------------------------------------------
    # Download queue (links waiting while the user's batch runs)
    # ------------------------------------------------------------------
    async def queue_add(self, data):
        import time, uuid
        data['_id'] = uuid.uuid4().hex[:10]
        data['added'] = time.time()
        await self.db.queue.insert_one(data)
        return data['_id']

    async def queue_list(self, user_id):
        return [q async for q in self.db.queue.find({'user_id': int(user_id)}).sort('added', 1)]

    async def queue_count(self, user_id):
        return await self.db.queue.count_documents({'user_id': int(user_id)})

    async def queue_pop(self, user_id):
        """Take the user's oldest waiting link out of the queue."""
        return await self.db.queue.find_one_and_delete({'user_id': int(user_id)}, sort=[('added', 1)])

    async def queue_remove(self, user_id, item_id):
        result = await self.db.queue.delete_one({'user_id': int(user_id), '_id': item_id})
        return result.deleted_count > 0

    async def queue_clear(self, user_id):
        result = await self.db.queue.delete_many({'user_id': int(user_id)})
        return result.deleted_count

    async def queue_users(self):
        return await self.db.queue.distinct('user_id')

    # ------------------------------------------------------------------
    # Telegram Stars payments
    # ------------------------------------------------------------------
    async def record_stars_payment(self, charge_id, data):
        """Store a Stars payment once. Returns False if it was already recorded."""
        from pymongo.errors import DuplicateKeyError
        try:
            await self.db.stars_payments.insert_one({'_id': charge_id, **data})
            return True
        except DuplicateKeyError:
            return False

    async def get_stars_payment(self, charge_id):
        return await self.db.stars_payments.find_one({'_id': charge_id})

    async def get_user_stars_payments(self, user_id, limit=10):
        cursor = self.db.stars_payments.find({'user_id': int(user_id)}).sort('time', -1).limit(limit)
        return [p async for p in cursor]

    async def update_stars_payment(self, charge_id, fields):
        await self.db.stars_payments.update_one({'_id': charge_id}, {'$set': fields})

    async def set_stars_subscription(self, user_id, charge_id, until):
        await self.col.update_one({'id': int(user_id)}, {'$set': {
            'stars_subscription': {'charge_id': charge_id, 'until': until, 'active': True}}})

    async def get_stars_subscription(self, user_id):
        user = await self.col.find_one({'id': int(user_id)})
        return (user or {}).get('stars_subscription')

    async def set_stars_subscription_active(self, user_id, active):
        await self.col.update_one({'id': int(user_id)},
                                  {'$set': {'stars_subscription.active': bool(active)}})

    # ------------------------------------------------------------------
    # Auto-sync (watch a source channel, copy new posts)
    # ------------------------------------------------------------------
    async def add_sync(self, data):
        import uuid
        data['_id'] = uuid.uuid4().hex[:8]
        await self.db.syncs.insert_one(data)
        return data['_id']

    async def get_syncs(self, user_id=None):
        query = {} if user_id is None else {'user_id': int(user_id)}
        return [s async for s in self.db.syncs.find(query)]

    async def get_sync(self, sync_id):
        return await self.db.syncs.find_one({'_id': sync_id})

    async def update_sync(self, sync_id, fields):
        await self.db.syncs.update_one({'_id': sync_id}, {'$set': fields})

    async def delete_sync(self, sync_id):
        await self.db.syncs.delete_one({'_id': sync_id})

    # ------------------------------------------------------------------
    # Expiry reminders
    # ------------------------------------------------------------------
    async def premium_expiring_between(self, start, end):
        cursor = self.col.find({'is_premium': True, 'premium_expiry': {'$gt': start, '$lte': end},
                                'expiry_reminded': {'$ne': True}})
        return [u async for u in cursor]

    async def premium_expired_unnotified(self, now, window=3 * 86400):
        cursor = self.col.find({
            'expired_notified': {'$ne': True},
            '$or': [
                {'is_premium': True, 'premium_expiry': {'$gt': now - window, '$lte': now}},
                {'is_premium': False, 'premium_expired_at': {'$gt': now - window, '$lte': now}},
            ]})
        return [u async for u in cursor]

    async def set_user_flag(self, user_id, field, value=True):
        await self.col.update_one({'id': int(user_id)}, {'$set': {field: value}})

    # ------------------------------------------------------------------
    # Scheduled broadcasts
    # ------------------------------------------------------------------
    async def add_broadcast(self, data):
        import uuid
        data['_id'] = uuid.uuid4().hex[:8]
        await self.db.broadcasts.insert_one(data)
        return data['_id']

    async def get_broadcast(self, bid):
        return await self.db.broadcasts.find_one({'_id': bid})

    async def update_broadcast(self, bid, fields):
        await self.db.broadcasts.update_one({'_id': bid}, {'$set': fields})

    async def delete_broadcast(self, bid):
        await self.db.broadcasts.delete_one({'_id': bid})

    async def due_broadcasts(self, now):
        cursor = self.db.broadcasts.find({'status': 'scheduled', 'send_at': {'$lte': now}})
        return [b async for b in cursor]

    async def interrupted_broadcasts(self):
        return [b async for b in self.db.broadcasts.find({'status': 'sending'})]

    async def scheduled_broadcasts(self):
        cursor = self.db.broadcasts.find({'status': 'scheduled'}).sort('send_at', 1)
        return [b async for b in cursor]


db = Database(DB_URI, DB_NAME)

