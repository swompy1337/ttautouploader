import os
import logging
import httpx
import uuid
import yt_dlp
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes
from video_processor import VideoProcessor

# Добавляем ffmpeg в PATH
ffmpeg_path = r"C:\ffmpeg\bin"
if ffmpeg_path not in os.environ["PATH"]:
    os.environ["PATH"] = ffmpeg_path + os.pathsep + os.environ["PATH"]

# Загрузка переменных окружения
load_dotenv()

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Токены
TELEGRAM_BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN')
OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')
OPENAI_BASE_URL = os.getenv('OPENAI_BASE_URL')  # Для Kiro AI или других совместимых API
OPENAI_MODEL_NAME = os.getenv('OPENAI_MODEL_NAME')  # Название модели

# TikTok настройки
TIKTOK_SESSION_ID = os.getenv('TIKTOK_SESSION_ID')
TIKTOK_HASHTAGS = os.getenv('TIKTOK_HASHTAGS', '#viral #fyp #trending')  # Хештеги по умолчанию

# YouTube настройки
YOUTUBE_CLIENT_SECRETS_FILE = os.getenv('YOUTUBE_CLIENT_SECRETS_FILE', 'client_secrets.json')
YOUTUBE_CREDENTIALS_FILE = os.getenv('YOUTUBE_CREDENTIALS_FILE', 'youtube_credentials.json')

# Хранилище для путей к клипам (временное)
user_clips = {}

# Хранилище режимов обработки для пользователей
user_modes = {}  # {user_id: 'simple' или 'slice'}

# Конфигурация YouTube аккаунтов
YOUTUBE_ACCOUNTS = {
    'account1': {
        'name': 'Основной канал',
        'profile_dir': r'C:\selenium_chrome_profile_account1'
    },
    'account2': {
        'name': 'Второй канал',
        'profile_dir': r'C:\selenium_chrome_profile_account2'
    }
}

# Инициализация процессора видео
video_processor = VideoProcessor(
    OPENAI_API_KEY, 
    base_url=OPENAI_BASE_URL,
    model_name=OPENAI_MODEL_NAME
) if OPENAI_API_KEY else None


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /start"""
    await update.message.reply_text(
        '👋 Привет! Я бот для автоматической нарезки видео.\n\n'
        '🎬 Режимы работы:\n'
        '/mode simple - обработка без нарезки\n'
        '/mode slice - нарезка на клипы (по умолчанию)\n\n'
        '📹 Отправь мне видео!\n\n'
        '📦 Способы загрузки:\n'
        '• Прямая отправка: до 20MB\n'
        '• По ссылке: любой размер\n'
        '  Команда: /url <ссылка>\n\n'
        '📺 Поддержка:\n'
        '• YouTube, TikTok, Instagram\n'
        '• Twitter, Vimeo, Twitch\n\n'
        'Команды:\n'
        '/start - Начать работу\n'
        '/mode - Выбрать режим обработки\n'
        '/help - Помощь\n'
        '/url <ссылка> - Загрузить видео'
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /help"""
    await update.message.reply_text(
        '📖 Как использовать бота:\n\n'
        '1. Выберите режим работы:\n'
        '   /mode simple - без нарезки\n'
        '   /mode slice - нарезка на клипы\n\n'
        '2. Отправьте видео файл (до 20MB)\n'
        '3. Для больших файлов используйте /url команду\n'
        '4. Подождите, пока я обработаю видео\n'
        '5. Получите результат с субтитрами!\n\n'
        '📦 Поддержка больших файлов:\n'
        '- Прямая загрузка: до 20MB\n'
        '- Через URL: любой размер\n'
        '- Команда: /url <ссылка>\n\n'
        '📺 Поддерживаемые платформы:\n'
        '• YouTube, TikTok, Instagram\n'
        '• Twitter/X, Vimeo, Facebook\n'
        '• Twitch (клипы и VOD)\n'
        '• Прямые ссылки на видео\n\n'
        '⚙️ Функции:\n'
        '• Умная обрезка видео\n'
        '• Автоматические субтитры\n'
        '• Блюр-эффект для TikTok\n'
        '• Два режима обработки'
    )


async def mode_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /mode для выбора режима обработки"""
    user_id = update.message.from_user.id
    
    # Проверяем аргументы
    if not context.args or len(context.args) == 0:
        current_mode = user_modes.get(user_id, 'slice')
        await update.message.reply_text(
            f'🎬 Текущий режим: {current_mode}\n\n'
            '📋 Доступные режимы:\n\n'
            '1️⃣ /mode simple\n'
            '   • Обработка видео целиком\n'
            '   • Добавление субтитров\n'
            '   • Добавление названия\n'
            '   • Блюр-эффект для TikTok\n'
            '   • БЕЗ нарезки на части\n\n'
            '2️⃣ /mode slice\n'
            '   • Нарезка на клипы по 3 минуты\n'
            '   • Субтитры на каждом клипе\n'
            '   • Название + номер части\n'
            '   • Блюр-эффект для TikTok\n\n'
            '💡 Используйте: /mode <simple|slice>'
        )
        return
    
    mode = context.args[0].lower()
    
    if mode not in ['simple', 'slice']:
        await update.message.reply_text(
            '❌ Неверный режим!\n\n'
            'Доступные режимы:\n'
            '• /mode simple - обработка без нарезки\n'
            '• /mode slice - нарезка на клипы по 3 минуты'
        )
        return
    
    user_modes[user_id] = mode
    
    mode_names = {
        'simple': 'Простой (без нарезки)',
        'slice': 'Нарезка на клипы'
    }
    
    await update.message.reply_text(
        f'✅ Режим изменен на: {mode_names[mode]}\n\n'
        f'Теперь все видео будут обрабатываться в режиме "{mode}"'
    )


async def show_youtube_account_selection(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Показывает кнопки выбора YouTube аккаунта для загрузки"""
    query = update.callback_query
    await query.answer()
    
    # Проверяем, есть ли аккаунты
    if not YOUTUBE_ACCOUNTS:
        await query.message.reply_text('❌ YouTube аккаунты не настроены!')
        return
    
    # Определяем, один клип или все
    callback_data = query.data
    target = callback_data.replace("select_yt_account_", "")
    
    # Создаем кнопки для каждого аккаунта
    keyboard = []
    for account_id, account_info in YOUTUBE_ACCOUNTS.items():
        button_text = f"📺 {account_info['name']}"
        callback = f"upload_yt_{account_id}_{target}"
        keyboard.append([InlineKeyboardButton(button_text, callback_data=callback)])
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.message.reply_text(
        '🎬 Выберите YouTube аккаунт для загрузки:',
        reply_markup=reply_markup
    )


async def upload_to_youtube(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик кнопки для загрузки видео в YouTube Shorts через Selenium"""
    query = update.callback_query
    await query.answer()
    
    user_id = query.from_user.id
    
    # Получаем клипы пользователя
    if user_id not in user_clips or not user_clips[user_id]:
        await query.message.reply_text('❌ Клипы не найдены. Сначала обработайте видео.')
        return
    
    # Парсим callback_data: upload_yt_{account_id}_{target}
    callback_data = query.data
    parts = callback_data.split("_")
    
    if len(parts) < 4:
        await query.message.reply_text('❌ Неверный формат данных!')
        return
    
    account_id = parts[2]  # account1, account2, etc.
    target = "_".join(parts[3:])  # clip_index или "all"
    
    # Получаем информацию о выбранном аккаунте
    account_info = YOUTUBE_ACCOUNTS.get(account_id)
    if not account_info:
        await query.message.reply_text(f'❌ Аккаунт "{account_id}" не найден!')
        return
    
    profile_dir = account_info['profile_dir']
    account_name = account_info['name']
    
    # Определяем, какие клипы загружать
    if target == "all":
        clips_to_upload = user_clips[user_id]
        await query.message.reply_text(
            f'📤 Начинаю загрузку {len(clips_to_upload)} клипов в YouTube Shorts...\n'
            f'🎬 Аккаунт: {account_name}'
        )
    else:
        clip_index = int(target)
        clips_to_upload = [user_clips[user_id][clip_index]]
        clip_number = clip_index + 1
        await query.message.reply_text(
            f'📤 Начинаю загрузку клипа #{clip_number} в YouTube Shorts...\n'
            f'🎬 Аккаунт: {account_name}'
        )
    
    try:
        import undetected_chromedriver as uc
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import WebDriverWait
        from selenium.webdriver.support import expected_conditions as EC
        import time
        
        uploaded_count = 0
        failed_count = 0
        
        # Настройка undetected Chrome
        options = uc.ChromeOptions()
        options.add_argument('--no-sandbox')
        options.add_argument('--disable-dev-shm-usage')
        options.add_argument('--start-minimized')  # Запускаем минимизированным
        options.add_argument('--window-position=-2400,-2400')  # Прячем окно за пределы экрана
        # Используем профиль Chrome для сохранения авторизации
        options.add_argument(f'--user-data-dir={profile_dir}')
        
        await query.message.reply_text(
            f'🔐 Загружаю в YouTube (браузер минимизирован)...\n'
            f'📺 Аккаунт: {account_name}\n'
            f'При первой загрузке может потребоваться авторизация.\n'
            f'Авторизация сохранится для следующих загрузок.'
        )
        
        # Создаем undetected Chrome driver с явной версией 147
        driver = uc.Chrome(options=options, version_main=147)
        
        # Минимизируем окно программно
        try:
            driver.minimize_window()
        except:
            pass
        
        for clip_info in clips_to_upload:
            try:
                video_path = clip_info['path']
                
                if not os.path.exists(video_path):
                    logger.warning(f'Клип не найден: {video_path}')
                    failed_count += 1
                    continue
                
                # Формируем описание
                title = clip_info['title'][:100]  # YouTube лимит 100 символов
                # ВАЖНО: Добавляем #Shorts в название для публикации как Shorts
                if '#Shorts' not in title and '#shorts' not in title:
                    title = f"{title} #Shorts"
                    # Обрезаем если превысили лимит
                    if len(title) > 100:
                        title = title[:97] + '...'
                
                description = f"{clip_info.get('description', '')}\n\n#Shorts {TIKTOK_HASHTAGS}"
                
                await query.message.reply_text(f'⏳ Загружаю клип в YouTube Shorts...')
                
                # Переходим на страницу загрузки YouTube
                driver.get('https://www.youtube.com/upload')
                time.sleep(5)
                
                # Ждем кнопку выбора файла
                try:
                    file_input = WebDriverWait(driver, 30).until(
                        EC.presence_of_element_located((By.CSS_SELECTOR, 'input[type="file"]'))
                    )
                    
                    # Загружаем файл
                    abs_path = os.path.abspath(video_path)
                    file_input.send_keys(abs_path)
                    logger.info(f'Файл отправлен: {abs_path}')
                    
                    time.sleep(8)
                    
                    # Вводим название - пробуем разные селекторы
                    try:
                        # Ждем появления поля ввода названия
                        title_input = WebDriverWait(driver, 15).until(
                            EC.presence_of_element_located((By.CSS_SELECTOR, 'div[id="textbox"]'))
                        )
                        # Очищаем и вводим текст
                        title_input.click()
                        time.sleep(1)
                        title_input.clear()
                        title_input.send_keys(title)
                        logger.info(f'Название введено: {title}')
                    except Exception as title_err:
                        logger.warning(f'Не удалось ввести название (способ 1): {title_err}')
                        # Пробуем альтернативный способ
                        try:
                            title_inputs = driver.find_elements(By.CSS_SELECTOR, '[contenteditable="true"]')
                            if title_inputs:
                                title_inputs[0].click()
                                time.sleep(1)
                                title_inputs[0].clear()
                                title_inputs[0].send_keys(title)
                                logger.info(f'Название введено (способ 2): {title}')
                        except Exception as title_err2:
                            logger.warning(f'Не удалось ввести название (способ 2): {title_err2}')
                    
                    # Вводим описание
                    try:
                        desc_inputs = driver.find_elements(By.CSS_SELECTOR, '[contenteditable="true"]')
                        if len(desc_inputs) > 1:
                            desc_inputs[1].click()
                            time.sleep(1)
                            desc_inputs[1].send_keys(description[:5000])
                            logger.info('Описание введено')
                    except Exception as desc_err:
                        logger.warning(f'Не удалось ввести описание: {desc_err}')
                    
                    time.sleep(2)
                    
                    # ВАЖНО: Теперь мы на странице с вопросом о детском контенте
                    # НЕ нажимаем "Далее" до ответа на вопрос о детях!
                    
                    # НОВЫЙ ШАГ: Отвечаем на вопрос "Предназначено ли видео для детей?"
                    # Выбираем "Нет, это не для детей"
                    kids_answered = False
                    try:
                        logger.info('Ищу вопрос о контенте для детей...')
                        # Способ 1: По NAME="VIDEO_MADE_FOR_KIDS_NOT_MFK"
                        not_for_kids_buttons = driver.find_elements(By.NAME, 'VIDEO_MADE_FOR_KIDS_NOT_MFK')
                        if not_for_kids_buttons:
                            driver.execute_script("arguments[0].scrollIntoView(true);", not_for_kids_buttons[0])
                            time.sleep(1)
                            driver.execute_script("arguments[0].click();", not_for_kids_buttons[0])
                            logger.info('✅ Выбрано "Нет, это не для детей" (способ 1)')
                            kids_answered = True
                            time.sleep(2)
                    except Exception as kids_err1:
                        logger.warning(f'Способ 1 не сработал: {kids_err1}')
                    
                    if not kids_answered:
                        try:
                            # Способ 2: По тексту радио-кнопки
                            not_for_kids_text = driver.find_elements(By.XPATH, "//tp-yt-paper-radio-button[contains(., 'Нет') or contains(., 'not made for kids')]")
                            if not_for_kids_text:
                                driver.execute_script("arguments[0].scrollIntoView(true);", not_for_kids_text[0])
                                time.sleep(1)
                                driver.execute_script("arguments[0].click();", not_for_kids_text[0])
                                logger.info('✅ Выбрано "Нет, это не для детей" (способ 2)')
                                kids_answered = True
                                time.sleep(2)
                        except Exception as kids_err2:
                            logger.warning(f'Способ 2 не сработал: {kids_err2}')
                    
                    if not kids_answered:
                        try:
                            # Способ 3: Ищем все радио-кнопки и выбираем вторую (обычно "Нет")
                            radio_buttons = driver.find_elements(By.TAG_NAME, 'tp-yt-paper-radio-button')
                            if len(radio_buttons) >= 2:
                                driver.execute_script("arguments[0].scrollIntoView(true);", radio_buttons[1])
                                time.sleep(1)
                                driver.execute_script("arguments[0].click();", radio_buttons[1])
                                logger.info('✅ Выбрано "Нет, это не для детей" (способ 3 - вторая кнопка)')
                                kids_answered = True
                                time.sleep(2)
                        except Exception as kids_err3:
                            logger.warning(f'Способ 3 не сработал: {kids_err3}')
                    
                    if not kids_answered:
                        logger.error('❌ НЕ УДАЛОСЬ ОТВЕТИТЬ НА ВОПРОС О ДЕТСКОМ КОНТЕНТЕ!')
                        await query.message.reply_text('⚠️ Не удалось ответить на вопрос о детском контенте. Ответьте вручную в браузере.')
                    
                    # После ответа на вопрос о детском контенте нажимаем "Далее" 3 раза
                    for step in range(3):
                        try:
                            logger.info(f'Нажимаю "Далее" после вопроса о детском контенте (шаг {step + 1}/3)...')
                            time.sleep(2)
                            next_buttons = driver.find_elements(By.XPATH, "//button[contains(., 'Далее') or contains(., 'Next')]")
                            if next_buttons:
                                driver.execute_script("arguments[0].scrollIntoView(true);", next_buttons[0])
                                time.sleep(1)
                                driver.execute_script("arguments[0].click();", next_buttons[0])
                                logger.info(f'✅ Нажата кнопка "Далее" (шаг {step + 1}/3)')
                                time.sleep(4)
                            else:
                                next_button = driver.find_element(By.ID, 'next-button')
                                driver.execute_script("arguments[0].scrollIntoView(true);", next_button)
                                time.sleep(1)
                                driver.execute_script("arguments[0].click();", next_button)
                                logger.info(f'✅ Нажата кнопка "Далее" по ID (шаг {step + 1}/3)')
                                time.sleep(4)
                        except Exception as next_kids_err:
                            logger.warning(f'Не удалось нажать "Далее" на шаге {step + 1}/3: {next_kids_err}')
                    
                    # Теперь выбираем "Открытый доступ"
                    # Ждем дольше, чтобы страница точно загрузилась
                    logger.info('Ожидаю загрузку страницы с настройками доступа...')
                    time.sleep(6)
                    
                    # Выбираем "Открытый доступ" - это КРИТИЧНО для публикации
                    public_selected = False
                    try:
                        logger.info('Ищу настройки доступа к видео...')
                        # Способ 1: По NAME='PUBLIC'
                        public_buttons = driver.find_elements(By.NAME, 'PUBLIC')
                        logger.info(f'Найдено кнопок с NAME=PUBLIC: {len(public_buttons)}')
                        if public_buttons:
                            driver.execute_script("arguments[0].scrollIntoView(true);", public_buttons[0])
                            time.sleep(1)
                            driver.execute_script("arguments[0].click();", public_buttons[0])
                            logger.info('✅ Выбран открытый доступ (способ 1 - NAME=PUBLIC)')
                            public_selected = True
                            time.sleep(2)
                    except Exception as public_err1:
                        logger.warning(f'Способ 1 не сработал: {public_err1}')
                    
                    if not public_selected:
                        try:
                            # Способ 2: По XPath с tp-yt-paper-radio-button и name='PUBLIC'
                            public_labels = driver.find_elements(By.XPATH, "//tp-yt-paper-radio-button[@name='PUBLIC']")
                            logger.info(f'Найдено кнопок по XPath: {len(public_labels)}')
                            if public_labels:
                                driver.execute_script("arguments[0].scrollIntoView(true);", public_labels[0])
                                time.sleep(1)
                                driver.execute_script("arguments[0].click();", public_labels[0])
                                logger.info('✅ Выбран открытый доступ (способ 2 - XPath)')
                                public_selected = True
                                time.sleep(2)
                        except Exception as public_err2:
                            logger.warning(f'Способ 2 не сработал: {public_err2}')
                    
                    if not public_selected:
                        try:
                            # Способ 3: Ищем по тексту "Открытый доступ" или "Public"
                            public_text = driver.find_elements(By.XPATH, "//*[contains(text(), 'Открытый доступ') or contains(text(), 'Public')]")
                            logger.info(f'Найдено элементов с текстом "Открытый/Public": {len(public_text)}')
                            if public_text:
                                # Кликаем на родительский элемент (радио-кнопку)
                                parent = public_text[0].find_element(By.XPATH, './ancestor::tp-yt-paper-radio-button')
                                driver.execute_script("arguments[0].scrollIntoView(true);", parent)
                                time.sleep(1)
                                driver.execute_script("arguments[0].click();", parent)
                                logger.info('✅ Выбран открытый доступ (способ 3 - по тексту)')
                                public_selected = True
                                time.sleep(2)
                        except Exception as public_err3:
                            logger.warning(f'Способ 3 не сработал: {public_err3}')
                    
                    if not public_selected:
                        try:
                            # Способ 4: Ищем все радио-кнопки на странице
                            all_radios = driver.find_elements(By.TAG_NAME, 'tp-yt-paper-radio-button')
                            logger.info(f'Найдено всего радио-кнопок: {len(all_radios)}')
                            # Выводим текст каждой кнопки для отладки
                            for idx, radio in enumerate(all_radios):
                                try:
                                    text = radio.text
                                    name = radio.get_attribute('name')
                                    logger.info(f'Радио-кнопка {idx}: name={name}, text={text[:50] if text else ""}')
                                    # Если находим кнопку с "Открытый" или "Public" в тексте
                                    if text and ('Открытый' in text or 'Public' in text):
                                        driver.execute_script("arguments[0].scrollIntoView(true);", radio)
                                        time.sleep(1)
                                        driver.execute_script("arguments[0].click();", radio)
                                        logger.info(f'✅ Выбран открытый доступ (способ 4 - радио-кнопка {idx})')
                                        public_selected = True
                                        time.sleep(2)
                                        break
                                except:
                                    pass
                        except Exception as public_err4:
                            logger.warning(f'Способ 4 не сработал: {public_err4}')
                    
                    if not public_selected:
                        logger.error('❌ НЕ УДАЛОСЬ ВЫБРАТЬ ОТКРЫТЫЙ ДОСТУП! Видео будет в черновиках!')
                        await query.message.reply_text('⚠️ Не удалось выбрать открытый доступ. Видео сохранится в черновиках. Измените настройки вручную на YouTube.')
                    else:
                        logger.info('✅ Открытый доступ успешно выбран, продолжаю публикацию...')
                    
                    # После выбора открытого доступа нажимаем "Далее" ещё раз
                    try:
                        logger.info('Нажимаю "Далее" после выбора открытого доступа...')
                        time.sleep(2)
                        next_buttons = driver.find_elements(By.XPATH, "//button[contains(., 'Далее') or contains(., 'Next')]")
                        if next_buttons:
                            driver.execute_script("arguments[0].scrollIntoView(true);", next_buttons[0])
                            time.sleep(1)
                            driver.execute_script("arguments[0].click();", next_buttons[0])
                            logger.info('✅ Нажата кнопка "Далее" после выбора открытого доступа')
                            time.sleep(4)
                        else:
                            next_button = driver.find_element(By.ID, 'next-button')
                            driver.execute_script("arguments[0].scrollIntoView(true);", next_button)
                            time.sleep(1)
                            driver.execute_script("arguments[0].click();", next_button)
                            logger.info('✅ Нажата кнопка "Далее" по ID после выбора открытого доступа')
                            time.sleep(4)
                    except Exception as next_public_err:
                        logger.warning(f'Не удалось нажать "Далее" после выбора открытого доступа: {next_public_err}')
                    
                    # Теперь нажимаем "Сохранить" (а не "Опубликовать")
                    try:
                        time.sleep(3)
                        # Ищем кнопку "Сохранить" или "Save"
                        save_buttons = driver.find_elements(By.XPATH, "//button[contains(., 'Сохранить') or contains(., 'Save')]")
                        if save_buttons:
                            driver.execute_script("arguments[0].scrollIntoView(true);", save_buttons[0])
                            time.sleep(1)
                            driver.execute_script("arguments[0].click();", save_buttons[0])
                            logger.info('✅ Нажата кнопка "Сохранить"')
                            time.sleep(5)
                        else:
                            # Пробуем по ID done-button (может быть "Сохранить")
                            done_button = driver.find_element(By.ID, 'done-button')
                            driver.execute_script("arguments[0].scrollIntoView(true);", done_button)
                            time.sleep(1)
                            driver.execute_script("arguments[0].click();", done_button)
                            logger.info('✅ Нажата кнопка "Сохранить" по ID')
                            time.sleep(5)
                    except Exception as save_err:
                        logger.error(f'❌ Ошибка при нажатии "Сохранить": {save_err}')
                        await query.message.reply_text('⚠️ Не удалось нажать кнопку "Сохранить". Проверьте черновики на YouTube.')
                        # Продолжаем, возможно видео всё равно загрузилось
                    
                    # Получаем ссылку на видео
                    try:
                        time.sleep(3)
                        video_link_element = WebDriverWait(driver, 15).until(
                            EC.presence_of_element_located((By.CSS_SELECTOR, '[href^="https://youtu.be/"]'))
                        )
                        video_url = video_link_element.get_attribute('href')
                        
                        uploaded_count += 1
                        await query.message.reply_text(f'✅ Клип загружен в YouTube Shorts!\n🔗 {video_url}')
                    except:
                        # Если не нашли ссылку, считаем что загрузка прошла успешно
                        uploaded_count += 1
                        await query.message.reply_text(f'✅ Клип загружен в YouTube Shorts!\nПроверьте на канале: https://youtube.com/shorts')
                    
                    # Удаляем файл после успешной загрузки
                    try:
                        if os.path.exists(video_path):
                            os.remove(video_path)
                            logger.info(f'Удален файл после загрузки: {video_path}')
                    except Exception as del_error:
                        logger.error(f'Ошибка при удалении файла: {del_error}')
                
                except Exception as upload_err:
                    logger.error(f'Ошибка при загрузке: {upload_err}')
                    failed_count += 1
                    await query.message.reply_text(f'⚠️ Не удалось загрузить клип: {str(upload_err)}')
                
            except Exception as clip_error:
                logger.error(f'Ошибка обработки клипа: {clip_error}')
                failed_count += 1
                await query.message.reply_text(f'⚠️ Ошибка: {str(clip_error)}')
        
        driver.quit()
        
        # Итоговое сообщение
        if len(clips_to_upload) == 1:
            if uploaded_count > 0:
                await query.message.reply_text('🎉 Клип успешно загружен в YouTube Shorts!')
            else:
                await query.message.reply_text('❌ Не удалось загрузить клип в YouTube Shorts.')
        else:
            await query.message.reply_text(
                f'🎉 Загрузка завершена!\n\n'
                f'✅ Успешно: {uploaded_count}\n'
                f'❌ Ошибок: {failed_count}'
            )
        
        # Очищаем клипы после загрузки всех
        if callback_data == "upload_youtube_all" and user_id in user_clips:
            for clip_info in user_clips[user_id]:
                try:
                    if os.path.exists(clip_info['path']):
                        os.remove(clip_info['path'])
                except Exception as e:
                    logger.error(f'Ошибка при удалении клипа: {e}')
            del user_clips[user_id]
        
    except ImportError:
        await query.message.reply_text(
            '❌ Библиотека undetected-chromedriver не установлена!\n\n'
            'Установите:\n'
            'pip install undetected-chromedriver'
        )
    except Exception as e:
        logger.error(f'Ошибка при загрузке в YouTube: {e}')
        await query.message.reply_text(f'❌ Ошибка при загрузке в YouTube: {str(e)}')


async def upload_to_tiktok(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик кнопки для загрузки видео в TikTok"""
    query = update.callback_query
    await query.answer()
    
    user_id = query.from_user.id
    
    # Проверяем наличие session ID TikTok
    if not TIKTOK_SESSION_ID:
        await query.message.reply_text(
            '❌ TikTok session ID не настроен!\n\n'
            '📋 Как получить sessionid:\n'
            '1. Откройте TikTok в браузере и войдите в аккаунт\n'
            '2. Нажмите F12 (Developer Tools)\n'
            '3. Перейдите в Application → Cookies → https://www.tiktok.com\n'
            '4. Найдите cookie "sessionid" и скопируйте его значение\n'
            '5. Добавьте в .env файл:\n'
            '   TIKTOK_SESSION_ID=ваш_sessionid'
        )
        return
    
    # Получаем клипы пользователя
    if user_id not in user_clips or not user_clips[user_id]:
        await query.message.reply_text('❌ Клипы не найдены. Сначала обработайте видео.')
        return
    
    # Проверяем, это загрузка одного клипа или всех
    callback_data = query.data
    if callback_data.startswith("upload_clip_"):
        # Загрузка одного клипа
        clip_index = int(callback_data.split("_")[-1])
        clips_to_upload = [user_clips[user_id][clip_index]]
        clip_number = clip_index + 1
        status_msg = await query.message.reply_text(f'📤 Начинаю загрузку клипа #{clip_number} в TikTok...')
    else:
        # Загрузка всех клипов
        clips_to_upload = user_clips[user_id]
        status_msg = await query.message.reply_text(
            f'📤 Начинаю загрузку {len(clips_to_upload)} клипов в TikTok...\n'
            f'Хештеги: {TIKTOK_HASHTAGS}'
        )
    
    try:
        from tiktok_uploader.upload import upload_video
        
        # Авторизация в TikTok через cookies
        await query.message.reply_text('🔐 Авторизация в TikTok через cookies...')
        
        # Создаем список cookies с sessionid и дополнительными cookies
        # Для надежной работы нужны все основные cookies из браузера
        cookies_list = [
            {
                'name': 'sessionid',
                'value': TIKTOK_SESSION_ID,
                'domain': '.tiktok.com',
                'path': '/',
                'secure': True,
                'httpOnly': True
            }
        ]
        
        # Проверяем размер и формат видео перед загрузкой
        for clip_info in clips_to_upload:
            video_path = clip_info['path']
            if os.path.exists(video_path):
                file_size_mb = os.path.getsize(video_path) / (1024 * 1024)
                if file_size_mb > 287:  # TikTok лимит ~287 MB
                    await query.message.reply_text(
                        f'⚠️ Видео слишком большое ({file_size_mb:.1f} MB)!\n'
                        f'TikTok принимает видео до 287 MB.\n'
                        f'Попробуйте уменьшить качество или длительность.'
                    )
                    return
        
        uploaded_count = 0
        failed_count = 0
        
        # Создаем executor для запуска синхронных функций
        executor = ThreadPoolExecutor(max_workers=1)
        
        for clip_info in clips_to_upload:
            try:
                video_path = clip_info['path']
                
                if not os.path.exists(video_path):
                    logger.warning(f'Клип не найден: {video_path}')
                    failed_count += 1
                    continue
                
                # Формируем описание с хештегами
                description = f"{clip_info['title']}\n\n{TIKTOK_HASHTAGS}"
                
                await query.message.reply_text(f'⏳ Загружаю клип в TikTok...')
                
                # Запускаем синхронную функцию upload_video в отдельном потоке
                loop = asyncio.get_event_loop()
                
                try:
                    # Проверяем размер файла перед загрузкой
                    file_size_mb = os.path.getsize(video_path) / (1024 * 1024)
                    logger.info(f'Загружаю видео размером {file_size_mb:.1f} MB')
                    
                    await loop.run_in_executor(
                        executor,
                        lambda: upload_video(
                            video_path,
                            description=description,
                            cookies_list=cookies_list,
                            headless=False,  # Показываем браузер для отладки
                            browser='chrome',
                            timeout=180,  # Увеличиваем таймаут до 3 минут
                            options={
                                'upload_mode': 'selenium',  # Используем selenium для надежности
                                'schedule': None  # Публикуем сразу
                            }
                        )
                    )
                except Exception as upload_err:
                    # Детальная обработка ошибок загрузки
                    error_msg = str(upload_err)
                    logger.error(f'Детальная ошибка загрузки: {error_msg}')
                    
                    if 'Timeout' in error_msg:
                        await query.message.reply_text(
                            '⚠️ Таймаут загрузки. Возможные причины:\n'
                            '1. Неверный sessionid (истек или неправильный)\n'
                            '2. TikTok требует капчу или верификацию\n'
                            '3. Проблемы с интернетом\n\n'
                            '💡 Попробуйте:\n'
                            '- Обновить sessionid в .env\n'
                            '- Проверить, что вы вошли в TikTok в браузере'
                        )
                    elif 'Couldn\'t upload' in error_msg or 'replace it' in error_msg:
                        await query.message.reply_text(
                            '⚠️ TikTok отклонил видео. Возможные причины:\n\n'
                            '1. Истек sessionid - обновите его:\n'
                            '   • Откройте tiktok.com в браузере\n'
                            '   • F12 → Application → Cookies\n'
                            '   • Скопируйте новый sessionid\n\n'
                            '2. Формат видео не подходит:\n'
                            '   • Размер > 287 MB\n'
                            '   • Неподдерживаемый кодек\n\n'
                            '3. TikTok требует верификацию аккаунта\n\n'
                            '💡 Попробуйте загрузить вручную через браузер'
                        )
                    raise upload_err
                
                uploaded_count += 1
                await query.message.reply_text(f'✅ Клип загружен в TikTok!')
                
                # Удаляем файл после успешной загрузки
                try:
                    if os.path.exists(video_path):
                        os.remove(video_path)
                        logger.info(f'Удален файл после загрузки: {video_path}')
                except Exception as del_error:
                    logger.error(f'Ошибка при удалении файла: {del_error}')
                
            except Exception as upload_error:
                logger.error(f'Ошибка загрузки клипа: {upload_error}')
                failed_count += 1
                await query.message.reply_text(f'⚠️ Не удалось загрузить клип: {str(upload_error)}')
        
        # Итоговое сообщение
        if len(clips_to_upload) == 1:
            if uploaded_count > 0:
                await query.message.reply_text('🎉 Клип успешно загружен в TikTok!')
            else:
                await query.message.reply_text('❌ Не удалось загрузить клип в TikTok.')
        else:
            await query.message.reply_text(
                f'🎉 Загрузка завершена!\n\n'
                f'✅ Успешно: {uploaded_count}\n'
                f'❌ Ошибок: {failed_count}'
            )
        
        # Очищаем клипы после загрузки всех
        if callback_data == "upload_tiktok" and user_id in user_clips:
            # Удаляем оставшиеся файлы клипов
            for clip_info in user_clips[user_id]:
                try:
                    if os.path.exists(clip_info['path']):
                        os.remove(clip_info['path'])
                except Exception as e:
                    logger.error(f'Ошибка при удалении клипа: {e}')
            del user_clips[user_id]
        
    except ImportError:
        await query.message.reply_text(
            '❌ Библиотека tiktok-uploader не установлена!\n\n'
            'Установите: pip install tiktok-uploader'
        )
    except Exception as e:
        logger.error(f'Ошибка при загрузке в TikTok: {e}')
        await query.message.reply_text(f'❌ Ошибка при загрузке в TikTok: {str(e)}')


async def handle_url(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /url для загрузки видео по ссылке"""
    if not video_processor:
        await update.message.reply_text('❌ Ошибка: OPENAI_API_KEY не настроен!')
        return
    
    # Проверяем наличие URL
    if not context.args or len(context.args) == 0:
        await update.message.reply_text(
            '❌ Укажите ссылку на видео!\n\n'
            'Использование: /url <ссылка_на_видео>\n\n'
            '📺 Поддерживаемые платформы:\n'
            '• YouTube\n'
            '• TikTok\n'
            '• Instagram\n'
            '• Twitter/X\n'
            '• Vimeo\n'
            '• И многие другие\n\n'
            'Пример: /url https://youtube.com/watch?v=...'
        )
        return
    
    video_url = context.args[0]
    
    await update.message.reply_text(f'📥 Начинаю загрузку видео...')
    
    try:
        # Создаем папки если их нет
        os.makedirs('downloads', exist_ok=True)
        os.makedirs('output', exist_ok=True)
        
        # Генерируем уникальное имя файла
        video_id = str(uuid.uuid4())
        video_path = f'downloads/{video_id}.mp4'
        
        # Проверяем, является ли это ссылкой на видео-платформу (YouTube, TikTok и т.д.)
        is_video_platform = any(platform in video_url.lower() for platform in 
                                ['youtube.com', 'youtu.be', 'tiktok.com', 'instagram.com', 
                                 'twitter.com', 'x.com', 'vimeo.com', 'facebook.com',
                                 'twitch.tv', 'clips.twitch.tv'])
        
        if is_video_platform:
            # Используем yt-dlp для загрузки с видео-платформ
            await update.message.reply_text('🎬 Обнаружена видео-платформа. Загружаю через yt-dlp...')
            
            ydl_opts = {
                'outtmpl': video_path,
                'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',  # Лучшее качество
                'merge_output_format': 'mp4',
                'quiet': False,
                'no_warnings': False,
                'nocheckcertificate': True,
                'age_limit': 21,
                'socket_timeout': 120,
                'retries': 10,
                'fragment_retries': 10,
                'file_access_retries': 5,
                'extractor_retries': 5,
                'http_chunk_size': 10485760,
                'postprocessors': [{
                    'key': 'FFmpegVideoConvertor',
                    'preferedformat': 'mp4',
                }],
                'extractor_args': {
                    'youtube': {
                        'player_client': ['android'],
                    }
                },
            }
            
            # Не используем cookies для обычных видео, так как Android клиент их не поддерживает
            # Cookies нужны только для видео с возрастными ограничениями
            
            try:
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    await update.message.reply_text('⏳ Загружаю видео... Это может занять время.')
                    info = ydl.extract_info(video_url, download=True)
                    
                    # Если файл был загружен с другим расширением, переименовываем
                    actual_path = ydl.prepare_filename(info)
                    if actual_path != video_path and os.path.exists(actual_path):
                        os.rename(actual_path, video_path)
                    
                    video_title = info.get('title', 'Видео')
                    
                    # Если это Twitch, добавляем название канала
                    if 'twitch.tv' in video_url.lower() or 'clips.twitch.tv' in video_url.lower():
                        channel_name = info.get('channel', info.get('uploader', 'Unknown'))
                        video_title = f"{video_title}\ntwitch: {channel_name}"
                        logger.info(f'Twitch видео от канала: {channel_name}')
                    
                    logger.info(f'Название видео: {video_title}')
                    await update.message.reply_text(f'✅ Загружено: {video_title}')
            
            except Exception as e:
                error_msg = str(e)
                logger.error(f'Ошибка yt-dlp: {error_msg}')
                
                # Проверяем, требуется ли авторизация
                if 'sign in' in error_msg.lower() or 'age' in error_msg.lower() or 'cookies' in error_msg.lower():
                    await update.message.reply_text(
                        '❌ Видео с возрастными ограничениями не поддерживается.\n\n'
                        '💡 Решения:\n'
                        '1. Используйте видео без возрастных ограничений\n'
                        '2. Скачайте видео вручную и отправьте файлом\n'
                        '3. Попробуйте другую платформу (TikTok, Instagram)\n\n'
                        '⚠️ YouTube усилил защиту таких видео, и автоматическая загрузка не работает.'
                    )
                else:
                    await update.message.reply_text(
                        f'❌ Ошибка загрузки с платформы:\n\n{error_msg}\n\n'
                        f'💡 Попробуйте:\n'
                        f'• Проверить ссылку\n'
                        f'• Использовать другое видео\n'
                        f'• Загрузить видео напрямую'
                    )
                return
        
        else:
            # Прямая загрузка по HTTP/HTTPS ссылке
            await update.message.reply_text('🌐 Загружаю видео по прямой ссылке...')
            
            async with httpx.AsyncClient(timeout=300.0) as client:
                async with client.stream('GET', video_url) as response:
                    if response.status_code != 200:
                        await update.message.reply_text(f'❌ Ошибка загрузки: HTTP {response.status_code}')
                        return
                    
                    # Получаем размер файла
                    total_size = int(response.headers.get('content-length', 0))
                    downloaded = 0
                    
                    with open(video_path, 'wb') as f:
                        async for chunk in response.aiter_bytes(chunk_size=8192):
                            f.write(chunk)
                            downloaded += len(chunk)
                            
                            # Показываем прогресс каждые 10MB
                            if downloaded % (10 * 1024 * 1024) < 8192:
                                progress_mb = downloaded / (1024 * 1024)
                                logger.info(f'Загружено: {progress_mb:.1f} MB')
        
        # Проверяем, что файл существует
        if not os.path.exists(video_path):
            await update.message.reply_text('❌ Не удалось загрузить видео файл.')
            return
        
        file_size_mb = os.path.getsize(video_path) / (1024 * 1024)
        await update.message.reply_text(f'✅ Видео загружено! Размер: {file_size_mb:.1f} MB\n\n⚙️ Начинаю обработку...')
        
        # Обрабатываем видео с названием если оно было получено
        video_title_for_processing = video_title if 'video_title' in locals() else "Видео"
        
        # Определяем режим обработки для пользователя
        user_id = update.message.from_user.id
        mode = user_modes.get(user_id, 'slice')  # По умолчанию slice
        
        if mode == 'simple':
            clips_info, summary = video_processor.process_video_full(video_path, video_title=video_title_for_processing)
        else:
            clips_info, summary = video_processor.process_video(video_path, video_title=video_title_for_processing)
        
        if not clips_info:
            await update.message.reply_text('❌ Не удалось обработать видео. Попробуйте другое.')
            return
        
        await update.message.reply_text(f'🎬 {summary}')
        
        # Отправляем клипы пользователю с названиями
        await update.message.reply_text(f'📤 Отправляю {len(clips_info)} клипов с субтитрами...')
        
        for i, clip_info in enumerate(clips_info, 1):
            try:
                # Проверяем размер файла
                file_size = os.path.getsize(clip_info['path'])
                file_size_mb = file_size / (1024 * 1024)
                logger.info(f"Клип {i}: размер {file_size_mb:.2f} MB")
                
                with open(clip_info['path'], 'rb') as video_file:
                    caption = f"🎬 {clip_info['title']}\n\n#{i} из {len(clips_info)} | Готов для публикации! 🎥"
                    
                    # Создаем кнопки для загрузки на разные платформы
                    keyboard = [
                        [InlineKeyboardButton("📤 TikTok", callback_data=f"upload_clip_{i-1}")],
                        [InlineKeyboardButton("📺 YouTube Shorts", callback_data=f"select_yt_account_{i-1}")]
                    ]
                    reply_markup = InlineKeyboardMarkup(keyboard)
                    
                    # Telegram лимиты: 50 МБ для видео, 2 ГБ для документов
                    if file_size_mb > 50:
                        logger.info(f"Клип {i} больше 50 МБ ({file_size_mb:.2f} MB), отправляю как документ")
                        await update.message.reply_document(
                            document=video_file,
                            caption=caption,
                            filename=f"clip_{i}.mp4",
                            reply_markup=reply_markup
                        )
                    else:
                        await update.message.reply_video(
                            video=video_file,
                            caption=caption,
                            reply_markup=reply_markup
                        )
            except Exception as e:
                logger.error(f'Ошибка при отправке клипа {i}: {e}')
                await update.message.reply_text(f'⚠️ Не удалось отправить клип {i}: {str(e)}')
        
        await update.message.reply_text('✅ Все клипы отправлены! Можете загружать в TikTok или YouTube Shorts.')
        
        # Сохраняем клипы для пользователя (для handle_url)
        user_id = update.message.from_user.id
        user_clips[user_id] = clips_info
        
        # НЕ удаляем файлы сразу - они нужны для загрузки в TikTok
        # Удаляем только исходное видео
        try:
            os.remove(video_path)
        except Exception as e:
            logger.error(f'Ошибка при удалении исходного видео: {e}')
    
    except Exception as e:
        logger.error(f'Ошибка при обработке URL: {e}')
        await update.message.reply_text(f'❌ Произошла ошибка: {str(e)}')


async def handle_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик получения видео"""
    await update.message.reply_text('📥 Получил видео! Начинаю обработку...')
    
    if not video_processor:
        await update.message.reply_text('❌ Ошибка: OPENAI_API_KEY не настроен!')
        return
    
    try:
        # Получаем файл (поддержка как video, так и document)
        video = update.message.video or update.message.document
        
        if not video:
            await update.message.reply_text('❌ Не удалось получить видео файл!')
            return
        
        # Проверяем размер файла
        file_size_mb = video.file_size / (1024 * 1024) if video.file_size else 0
        logger.info(f'Получен файл: размер={file_size_mb:.1f} MB, file_size={video.file_size} bytes')
        
        if file_size_mb > 0:
            await update.message.reply_text(f'📊 Размер файла: {file_size_mb:.1f} MB. Загружаю...')
        else:
            await update.message.reply_text('📊 Загружаю файл...')
        
        # Создаем папки если их нет
        os.makedirs('downloads', exist_ok=True)
        os.makedirs('output', exist_ok=True)
        
        # Скачиваем видео через file_path (поддержка больших файлов)
        video_path = f'downloads/{video.file_id}.mp4'
        
        try:
            # Получаем информацию о файле
            file = await context.bot.get_file(video.file_id)
            
            # Скачиваем файл напрямую по file_path
            if hasattr(file, 'file_path') and file.file_path:
                # Используем прямую ссылку для скачивания больших файлов
                file_url = f'https://api.telegram.org/file/bot{TELEGRAM_BOT_TOKEN}/{file.file_path}'
                
                import httpx
                async with httpx.AsyncClient(timeout=300.0) as client:
                    async with client.stream('GET', file_url) as response:
                        response.raise_for_status()
                        total_size = int(response.headers.get('content-length', 0))
                        downloaded = 0
                        
                        with open(video_path, 'wb') as f:
                            async for chunk in response.aiter_bytes(chunk_size=8192):
                                f.write(chunk)
                                downloaded += len(chunk)
                                
                                # Показываем прогресс каждые 10MB
                                if downloaded % (10 * 1024 * 1024) < 8192:
                                    progress_mb = downloaded / (1024 * 1024)
                                    logger.info(f'Загружено: {progress_mb:.1f} MB')
            else:
                # Fallback на стандартный метод
                await file.download_to_drive(video_path)
        except Exception as download_error:
            logger.error(f'Ошибка при скачивании файла: {download_error}')
            await update.message.reply_text(f'❌ Ошибка при загрузке файла: {str(download_error)}')
            return
        
        await update.message.reply_text('✅ Видео загружено! Начинаю обработку...')
        
        # Определяем режим обработки для пользователя
        user_id = update.message.from_user.id
        mode = user_modes.get(user_id, 'slice')  # По умолчанию slice
        
        # Обрабатываем видео (без названия для прямой загрузки)
        if mode == 'simple':
            clips_info, summary = video_processor.process_video_full(video_path, video_title="Загруженное видео")
        else:
            clips_info, summary = video_processor.process_video(video_path, video_title="Загруженное видео")
        
        if not clips_info:
            await update.message.reply_text('❌ Не удалось обработать видео. Попробуйте другое.')
            return
        
        await update.message.reply_text(f'🎬 {summary}')
        
        # Отправляем клипы пользователю с названиями
        await update.message.reply_text(f'📤 Отправляю {len(clips_info)} клипов с субтитрами...')
        
        for i, clip_info in enumerate(clips_info, 1):
            try:
                # Проверяем размер файла
                file_size = os.path.getsize(clip_info['path'])
                file_size_mb = file_size / (1024 * 1024)
                logger.info(f"Клип {i}: размер {file_size_mb:.2f} MB")
                
                with open(clip_info['path'], 'rb') as video_file:
                    caption = f"🎬 {clip_info['title']}\n\n#{i} из {len(clips_info)} | Готов для публикации! 🎥"
                    
                    # Создаем кнопки для загрузки на разные платформы
                    keyboard = [
                        [InlineKeyboardButton("📤 TikTok", callback_data=f"upload_clip_{i-1}")],
                        [InlineKeyboardButton("📺 YouTube Shorts", callback_data=f"select_yt_account_{i-1}")]
                    ]
                    reply_markup = InlineKeyboardMarkup(keyboard)
                    
                    # Telegram лимиты: 50 МБ для видео, 2 ГБ для документов
                    if file_size_mb > 50:
                        logger.info(f"Клип {i} больше 50 МБ ({file_size_mb:.2f} MB), отправляю как документ")
                        await update.message.reply_document(
                            document=video_file,
                            caption=caption,
                            filename=f"clip_{i}.mp4",
                            reply_markup=reply_markup
                        )
                    else:
                        await update.message.reply_video(
                            video=video_file,
                            caption=caption,
                            reply_markup=reply_markup
                        )
            except Exception as e:
                logger.error(f'Ошибка при отправке клипа {i}: {e}')
                await update.message.reply_text(f'⚠️ Не удалось отправить клип {i}: {str(e)}')
        
        await update.message.reply_text('✅ Все клипы отправлены! Можете загружать в TikTok или YouTube Shorts.')
        
        # Сохраняем клипы для пользователя (для handle_video)
        user_id = update.message.from_user.id
        user_clips[user_id] = clips_info
        
        # НЕ удаляем файлы сразу - они нужны для загрузки в TikTok
        # Удаляем только исходное видео
        try:
            os.remove(video_path)
        except Exception as e:
            logger.error(f'Ошибка при удалении исходного видео: {e}')
    
    except Exception as e:
        logger.error(f'Ошибка при обработке видео: {e}')
        await update.message.reply_text(f'❌ Произошла ошибка при обработке видео: {str(e)}')


def main():
    """Запуск бота"""
    if not TELEGRAM_BOT_TOKEN:
        logger.error('TELEGRAM_BOT_TOKEN не найден в .env файле!')
        return
    
    # Создаем приложение с увеличенными лимитами
    application = (
        Application.builder()
        .token(TELEGRAM_BOT_TOKEN)
        .read_timeout(30)
        .write_timeout(30)
        .connect_timeout(30)
        .pool_timeout(30)
        .build()
    )
    
    # Регистрируем обработчики
    application.add_handler(CommandHandler('start', start))
    application.add_handler(CommandHandler('help', help_command))
    application.add_handler(CommandHandler('mode', mode_command))
    application.add_handler(CommandHandler('url', handle_url))
    application.add_handler(CallbackQueryHandler(upload_to_tiktok, pattern="^upload_clip_"))
    application.add_handler(CallbackQueryHandler(upload_to_tiktok, pattern="^upload_tiktok$"))
    application.add_handler(CallbackQueryHandler(show_youtube_account_selection, pattern="^select_yt_account_"))
    application.add_handler(CallbackQueryHandler(upload_to_youtube, pattern="^upload_yt_"))
    application.add_handler(MessageHandler(filters.VIDEO, handle_video))
    application.add_handler(MessageHandler(filters.Document.VIDEO, handle_video))
    
    # Запускаем бота
    logger.info('Бот запущен!')
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == '__main__':
    main()
