import asyncio
import logging
import os
import json
import signal
import random
import time
import sys
from datetime import datetime
import psycopg2
from psycopg2.extras import RealDictCursor
from telethon import TelegramClient, events
from telethon.tl.patched import MessageService
from telethon.errors.rpcerrorlist import FloodWaitError, SessionPasswordNeededError

# ========== إعدادات التطبيق ==========
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO,
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)

# ========== إعدادات الحسابات ==========
ACCOUNTS = [
    {
        'name': 'account1',
        'api_id': 1626016,
        'api_hash': '76548596875fb99cca5c77fa2b11fc92',
        'session': 'sessions/account1',
        'source_chat': 'cozmoBooks',
        'to_chat': 'akooaaj',
    },
    {
        'name': 'account2',
        'api_id': 37455278,
        'api_hash': '5432caa3c48372d0992142a8ed6dbef4',
        'session': 'sessions/account2',
        'source_chat': 'cozmoBooks',
        'to_chat': 'akooaaj',
    },
    {
        'name': 'account3',
        'api_id': 32011443,
        'api_hash': '0b502613aaee6cf952fc801e2aa2b79a',
        'session': 'sessions/account3',
        'source_chat': 'cozmoBooks',
        'to_chat': 'akooaaj',
    }
]

# ========== إعداد قاعدة البيانات ==========
def get_db_connection():
    """إنشاء اتصال بقاعدة البيانات"""
    try:
        # Railway يوفر هذه المتغيرات تلقائياً
        conn = psycopg2.connect(
            dbname=os.getenv('PGDATABASE', 'postgres'),
            user=os.getenv('PGUSER', 'postgres'),
            password=os.getenv('PGPASSWORD', ''),
            host=os.getenv('PGHOST', 'localhost'),
            port=os.getenv('PGPORT', '5432')
        )
        return conn
    except Exception as e:
        logger.error(f"❌ فشل الاتصال بقاعدة البيانات: {e}")
        return None

def init_database():
    """تهيئة قاعدة البيانات عند التشغيل الأول"""
    conn = get_db_connection()
    if not conn:
        return False
    
    try:
        cur = conn.cursor()
        
        # جدول التقدم العام
        cur.execute('''
            CREATE TABLE IF NOT EXISTS progress (
                id SERIAL PRIMARY KEY,
                last_id INTEGER DEFAULT 0,
                starting_point INTEGER DEFAULT 0,
                current_account VARCHAR(50) DEFAULT 'account1',
                msg_counter INTEGER DEFAULT 0,
                last_successful_account VARCHAR(50) DEFAULT 'account1',
                delay_index INTEGER DEFAULT 0,
                last_update TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # جدول سجل النشاط
        cur.execute('''
            CREATE TABLE IF NOT EXISTS activity_log (
                id SERIAL PRIMARY KEY,
                account_name VARCHAR(50),
                message_id INTEGER,
                action VARCHAR(20),
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # إدخال بيانات أولية إذا كان الجدول فارغاً
        cur.execute("SELECT COUNT(*) FROM progress")
        if cur.fetchone()[0] == 0:
            cur.execute('''
                INSERT INTO progress 
                (last_id, starting_point, current_account, msg_counter, last_successful_account, delay_index)
                VALUES (166867, 37880, 'account1', 0, 'account2', 0)
            ''')
            logger.info("✅ تم إنشاء البيانات الأولية في قاعدة البيانات")
        
        conn.commit()
        cur.close()
        conn.close()
        logger.info("✅ تم تهيئة قاعدة البيانات بنجاح")
        return True
    except Exception as e:
        logger.error(f"❌ خطأ في تهيئة قاعدة البيانات: {e}")
        conn.rollback()
        return False

# ========== دوال قاعدة البيانات ==========
def get_progress():
    """جلب بيانات التقدم"""
    conn = get_db_connection()
    if not conn:
        return {}
    
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("SELECT * FROM progress ORDER BY id DESC LIMIT 1")
        result = cur.fetchone()
        cur.close()
        conn.close()
        return dict(result) if result else {}
    except Exception as e:
        logger.error(f"❌ خطأ في جلب التقدم: {e}")
        return {}

def update_progress(**kwargs):
    """تحديث بيانات التقدم"""
    conn = get_db_connection()
    if not conn:
        return False
    
    try:
        cur = conn.cursor()
        
        # بناء استعلام UPDATE ديناميكي
        set_clause = []
        values = []
        for key, value in kwargs.items():
            set_clause.append(f"{key} = %s")
            values.append(value)
        
        values.append(datetime.now())  # last_update
        set_clause.append("last_update = %s")
        
        query = f"UPDATE progress SET {', '.join(set_clause)} WHERE id = (SELECT id FROM progress ORDER BY id DESC LIMIT 1)"
        cur.execute(query, values)
        conn.commit()
        
        affected = cur.rowcount
        cur.close()
        conn.close()
        
        if affected > 0:
            logger.debug(f"✅ تم تحديث التقدم: {kwargs}")
            return True
        return False
    except Exception as e:
        logger.error(f"❌ خطأ في تحديث التقدم: {e}")
        conn.rollback()
        return False

def log_activity(account_name, message_id, action):
    """تسجيل النشاط في قاعدة البيانات"""
    conn = get_db_connection()
    if not conn:
        return
    
    try:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO activity_log (account_name, message_id, action) VALUES (%s, %s, %s)",
            (account_name, message_id, action)
        )
        conn.commit()
        cur.close()
        conn.close()
    except Exception as e:
        logger.error(f"❌ خطأ في تسجيل النشاط: {e}")

# ========== دوال التقدم ==========
def get_last_id():
    progress = get_progress()
    return progress.get('last_id', 0)

def save_last_id(current_id):
    update_progress(last_id=current_id)
    log_activity('system', current_id, 'update_last_id')

def get_account_counter():
    progress = get_progress()
    return progress.get('msg_counter', 0)

def get_current_account():
    progress = get_progress()
    return progress.get('current_account', 'account1')

# ========== دوال Telegram ==========
async def login_account(account):
    """تسجيل دخول حساب واحد"""
    try:
        # إنشاء مجلد الجلسات إذا لم يكن موجوداً
        os.makedirs('sessions', exist_ok=True)
        
        client = TelegramClient(
            account['session'],
            account['api_id'],
            account['api_hash']
        )
        
        await client.connect()
        
        if not await client.is_user_authorized():
            logger.warning(f"[{account['name']}] ❌ الحساب غير مصرح به. يحتاج تسجيل دخول يدوي.")
            await client.disconnect()
            return None
        
        me = await client.get_me()
        logger.info(f"[{account['name']}] ✅ جاهز: {me.first_name} (ID: {me.id})")
        
        return client
    except SessionPasswordNeededError:
        logger.error(f"[{account['name']}] 🔐 الحساب محمي بكلمة سر ثنائية التحقق")
        return None
    except Exception as e:
        logger.error(f"[{account['name']}] ❌ خطأ في التسجيل: {e}")
        return None

async def forward_messages(client, account, start_id):
    """نقل الرسائل لحساب معين"""
    msg_counter = get_account_counter()
    delay_pattern = [0.1, 0.3, 0.5, 0.2, 0.3, 0.7, 0.4]
    
    try:
        source = await client.get_entity(account['source_chat'])
        destination = await client.get_entity(account['to_chat'])
        
        async for message in client.iter_messages(
            source, 
            min_id=start_id, 
            reverse=True,
            limit=1000
        ):
            if isinstance(message, MessageService):
                continue
            
            # نقل الرسالة
            await client.forward_messages(destination, message)
            
            # تحديث التقدم
            msg_counter += 1
            update_progress(
                last_id=message.id,
                msg_counter=msg_counter,
                current_account=account['name']
            )
            log_activity(account['name'], message.id, 'forwarded')
            
            logger.info(f"[{account['name']}] ✅ نقل {message.id} | العداد: {msg_counter}")
            
            # تأخير عشوائي
            delay_idx = msg_counter % len(delay_pattern)
            delay = delay_pattern[delay_idx] * random.uniform(0.8, 1.2)
            await asyncio.sleep(delay)
            
            if msg_counter >= 1000:
                logger.info(f"[{account['name']}] 🎉 اكتمل 1000 رسالة!")
                update_progress(msg_counter=0)
                return True
            
        return False
    except FloodWaitError as e:
        logger.warning(f"[{account['name']}] ⏳ FloodWait: انتظر {e.seconds} ثانية")
        await asyncio.sleep(e.seconds + 5)
        return False
    except Exception as e:
        logger.error(f"[{account['name']}] ❌ خطأ في النقل: {e}")
        return False

# ========== الدالة الرئيسية ==========
async def main():
    """الدالة الرئيسية للتطبيق"""
    logger.info("🚀 بدء تشغيل التطبيق على Railway")
    
    # تهيئة قاعدة البيانات
    if len(sys.argv) > 1 and sys.argv[1] == '--init-db':
        logger.info("🛠  تهيئة قاعدة البيانات...")
        init_database()
        return
    
    # تهيئة عادية
    if not init_database():
        logger.error("❌ فشل تهيئة قاعدة البيانات. الخروج...")
        return
    
    # تسجيل دخول جميع الحسابات
    logger.info("🔐 تسجيل دخول الحسابات...")
    clients = []
    
    for account in ACCOUNTS:
        client = await login_account(account)
        if client:
            clients.append((account, client))
    
    if not clients:
        logger.error("❌ لا يوجد حسابات مسجلة دخول. الخروج...")
        return
    
    logger.info(f"✅ {len(clients)} حساب جاهز للعمل")
    
    # بدء عملية النقل
    try:
        while True:
            progress = get_progress()
            current_account_name = progress.get('current_account', 'account1')
            last_id = progress.get('last_id', 0)
            
            # البحث عن الحساب الحالي
            current_client = None
            current_account_config = None
            
            for account_config, client in clients:
                if account_config['name'] == current_account_name:
                    current_client = client
                    current_account_config = account_config
                    break
            
            if not current_client:
                logger.error(f"❌ حساب {current_account_name} غير موجود")
                # استخدم أول حساب متاح
                current_account_config, current_client = clients[0]
                update_progress(current_account=current_account_config['name'])
            
            logger.info(f"🔄 استخدام حساب: {current_account_config['name']}")
            
            # نقل الرسائل
            completed = await forward_messages(
                current_client, 
                current_account_config, 
                last_id
            )
            
            if completed:
                # تبديل للحساب التالي
                current_idx = next(
                    i for i, (acc, _) in enumerate(clients) 
                    if acc['name'] == current_account_config['name']
                )
                next_idx = (current_idx + 1) % len(clients)
                next_account = clients[next_idx][0]
                
                update_progress(
                    current_account=next_account['name'],
                    msg_counter=0,
                    last_successful_account=current_account_config['name']
                )
                
                logger.info(f"⏭  تبديل إلى حساب: {next_account['name']}")
                await asyncio.sleep(180)  # انتظر 3 دقائق قبل البدء بالحساب التالي
            
            await asyncio.sleep(5)
            
    except KeyboardInterrupt:
        logger.info("🛑 إيقاف التطبيق بطلب المستخدم")
    except Exception as e:
        logger.error(f"❌ خطأ غير متوقع: {e}")
    finally:
        # إغلاق جميع الاتصالات
        for _, client in clients:
            await client.disconnect()
        logger.info("👋 تم إغلاق جميع الاتصالات")

# ========== نقطة الدخول ==========
if __name__ == "__main__":
    # إشارات الإيقاف
    def signal_handler(sig, frame):
        logger.info("🛑 تلقي إشارة إيقاف...")
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    # تشغيل التطبيق
    asyncio.run(main())
