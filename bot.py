import os
import logging
import httpx
import uuid
import yt_dlp
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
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
                    
                    # Telegram лимиты: 50 МБ для видео, 2 ГБ для документов
                    if file_size_mb > 50:
                        logger.info(f"Клип {i} больше 50 МБ ({file_size_mb:.2f} MB), отправляю как документ")
                        await update.message.reply_document(
                            document=video_file,
                            caption=caption,
                            filename=f"clip_{i}.mp4"
                        )
                    else:
                        await update.message.reply_video(
                            video=video_file,
                            caption=caption
                        )
            except Exception as e:
                logger.error(f'Ошибка при отправке клипа {i}: {e}')
                await update.message.reply_text(f'⚠️ Не удалось отправить клип {i}: {str(e)}')
        
        await update.message.reply_text('✅ Все клипы отправлены! Можете загружать в TikTok.')
        
        # Очистка файлов
        try:
            os.remove(video_path)
            for clip_info in clips_info:
                if os.path.exists(clip_info['path']):
                    os.remove(clip_info['path'])
        except Exception as e:
            logger.error(f'Ошибка при очистке файлов: {e}')
    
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
                    
                    # Telegram лимиты: 50 МБ для видео, 2 ГБ для документов
                    if file_size_mb > 50:
                        logger.info(f"Клип {i} больше 50 МБ ({file_size_mb:.2f} MB), отправляю как документ")
                        await update.message.reply_document(
                            document=video_file,
                            caption=caption,
                            filename=f"clip_{i}.mp4"
                        )
                    else:
                        await update.message.reply_video(
                            video=video_file,
                            caption=caption
                        )
            except Exception as e:
                logger.error(f'Ошибка при отправке клипа {i}: {e}')
                await update.message.reply_text(f'⚠️ Не удалось отправить клип {i}: {str(e)}')
        
        await update.message.reply_text('✅ Все клипы отправлены! Можете загружать в TikTok.')
        
        # Очистка файлов
        try:
            os.remove(video_path)
            for clip_info in clips_info:
                if os.path.exists(clip_info['path']):
                    os.remove(clip_info['path'])
        except Exception as e:
            logger.error(f'Ошибка при очистке файлов: {e}')
    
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
    application.add_handler(MessageHandler(filters.VIDEO, handle_video))
    application.add_handler(MessageHandler(filters.Document.VIDEO, handle_video))
    
    # Запускаем бота
    logger.info('Бот запущен!')
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == '__main__':
    main()
