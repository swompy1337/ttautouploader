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

# Хранилище для путей к клипам (временное)
user_clips = {}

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
        '📹 Отправь мне длинное видео, и я нарежу его на короткие клипы по 3 минуты с субтитрами!\n\n'
        '📦 Способы загрузки:\n'
        '• Прямая отправка: до 20MB\n'
        '• По ссылке: любой размер\n'
        '  Команда: /url <ссылка>\n\n'
        '📺 Поддержка:\n'
        '• YouTube, TikTok, Instagram\n'
        '• Twitter, Vimeo и другие\n\n'
        'Команды:\n'
        '/start - Начать работу\n'
        '/help - Помощь\n'
        '/url <ссылка> - Загрузить видео'
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /help"""
    await update.message.reply_text(
        '📖 Как использовать бота:\n\n'
        '1. Отправьте мне видео файл (до 20MB)\n'
        '2. Для больших файлов используйте /url команду\n'
        '3. Подождите, пока я обработаю видео\n'
        '4. Получите нарезанные клипы по 3 минуты с субтитрами\n\n'
        '📦 Поддержка больших файлов:\n'
        '- Прямая загрузка: до 20MB\n'
        '- Через URL: любой размер\n'
        '- Команда: /url <ссылка>\n\n'
        '📺 Поддерживаемые платформы:\n'
        '• YouTube, TikTok, Instagram\n'
        '• Twitter/X, Vimeo, Facebook\n'
        '• Прямые ссылки на видео\n\n'
        '⚙️ Функции:\n'
        '• Умная обрезка видео\n'
        '• Автоматические субтитры\n'
        '• Оптимальное размещение элементов'
    )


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
        
        # Создаем список cookies с sessionid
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
                    await loop.run_in_executor(
                        executor,
                        lambda: upload_video(
                            video_path,
                            description=description,
                            cookies_list=cookies_list,
                            headless=False,  # Показываем браузер для отладки
                            browser='chrome',
                            timeout=120  # Увеличиваем таймаут до 2 минут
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
                                 'twitter.com', 'x.com', 'vimeo.com', 'facebook.com'])
        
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
                    caption = f"🎬 {clip_info['title']}\n\n#{i} из {len(clips_info)} | Готов для TikTok! 🎥"
                    
                    # Создаем кнопку для загрузки этого конкретного клипа
                    keyboard = [[InlineKeyboardButton("📤 Выложить в TikTok", callback_data=f"upload_clip_{i-1}")]]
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
        
        await update.message.reply_text('✅ Все клипы отправлены! Можете загружать в TikTok.')
        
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
        
        # Обрабатываем видео (без названия для прямой загрузки)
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
                    caption = f"🎬 {clip_info['title']}\n\n#{i} из {len(clips_info)} | Готов для TikTok! 🎥"
                    
                    # Создаем кнопку для загрузки этого конкретного клипа
                    keyboard = [[InlineKeyboardButton("📤 Выложить в TikTok", callback_data=f"upload_clip_{i-1}")]]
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
        
        await update.message.reply_text('✅ Все клипы отправлены! Можете загружать в TikTok.')
        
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
    application.add_handler(CommandHandler('url', handle_url))
    application.add_handler(CallbackQueryHandler(upload_to_tiktok, pattern="^upload_clip_"))
    application.add_handler(CallbackQueryHandler(upload_to_tiktok, pattern="^upload_tiktok$"))
    application.add_handler(MessageHandler(filters.VIDEO, handle_video))
    application.add_handler(MessageHandler(filters.Document.VIDEO, handle_video))
    
    # Запускаем бота
    logger.info('Бот запущен!')
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == '__main__':
    main()
