import os
import cv2
import base64
from openai import OpenAI
import logging
import subprocess

# Настройка пути к ffmpeg ДО импорта moviepy
os.environ["IMAGEIO_FFMPEG_EXE"] = r"C:\ffmpeg\bin\ffmpeg.exe"
os.environ["FFMPEG_BINARY"] = r"C:\ffmpeg\bin\ffmpeg.exe"
# Устанавливаем UTF-8 для subprocess, чтобы избежать проблем с кодировкой
os.environ["PYTHONIOENCODING"] = "utf-8"

from moviepy.editor import VideoFileClip

logger = logging.getLogger(__name__)


class VideoProcessor:
    """Класс для обработки и анализа видео с помощью AI"""
    
    def __init__(self, openai_api_key, base_url=None, model_name=None):
        # Настройка клиента для работы с Kiro AI или OpenAI
        if base_url:
            self.client = OpenAI(api_key=openai_api_key, base_url=base_url)
        else:
            self.client = OpenAI(api_key=openai_api_key)
        
        self.model_name = model_name or "gpt-4o"  # Модель по умолчанию
        self.simple_clip_duration = 179  # Длительность клипа (3 минуты)
    
    def extract_audio_transcript(self, video_path):
        """Извлекает аудио из видео и транскрибирует его с помощью Whisper API или локально"""
        try:
            logger.info("=== НАЧАЛО ТРАНСКРИПЦИИ ===")
            logger.info("Извлекаю аудио из видео для транскрипции...")
            
            # Извлекаем аудио во временный файл
            video = VideoFileClip(video_path)
            audio_path = video_path.replace('.mp4', '_audio.mp3')
            
            if video.audio is not None:
                logger.info(f"Аудио дорожка найдена, сохраняю в: {audio_path}")
                video.audio.write_audiofile(audio_path, logger=None, verbose=False)
                # НЕ закрываем видео здесь - аудио нужно для дальнейшей обработки
                # video.close()  # УБРАНО
                
                # Проверяем что файл создан
                if not os.path.exists(audio_path):
                    logger.error(f"Аудио файл не создан: {audio_path}")
                    video.close()
                    return "", []
                
                file_size = os.path.getsize(audio_path) / (1024 * 1024)
                logger.info(f"Аудио файл создан: {file_size:.2f} MB")
                
                logger.info("Транскрибирую аудио...")
                
                # Проверяем, используется ли кастомный base_url (например, Kiro AI)
                use_local_whisper = False
                if hasattr(self.client, 'base_url') and 'openai.com' not in str(self.client.base_url):
                    logger.info(f"Обнаружен кастомный провайдер: {self.client.base_url}")
                    logger.info("Кастомные провайдеры могут не поддерживать Whisper API, использую локальную модель")
                    use_local_whisper = True
                
                # Используем локальную модель Whisper для кастомных провайдеров
                if use_local_whisper:
                    try:
                        import whisper
                        logger.info("✅ Библиотека whisper найдена")
                        logger.info("Загружаю локальную модель Whisper 'turbo' (это может занять время при первом запуске)...")
                        
                        # Используем FP32 вместо FP16 для CPU
                        import torch
                        device = "cuda" if torch.cuda.is_available() else "cpu"
                        model = whisper.load_model("turbo", device=device)
                        logger.info(f"✅ Модель загружена на устройство: {device}")
                        
                        logger.info(f"Транскрибирую аудио локально с пословными метками: {audio_path}")
                        # Явно указываем fp16=False для CPU
                        result = model.transcribe(
                            audio_path, 
                            language="ru", 
                            verbose=True, 
                            word_timestamps=True,
                            fp16=False  # Отключаем FP16 для CPU
                        )
                        
                        # Удаляем временный аудио файл
                        os.remove(audio_path)
                        logger.info("Аудио файл удален")
                        
                        transcript_text = result['text']
                        segments = []
                        
                        # Извлекаем пословные сегменты
                        if 'segments' in result:
                            for segment in result['segments']:
                                # Если есть пословные метки, используем их
                                if 'words' in segment and segment['words']:
                                    for word_info in segment['words']:
                                        segments.append({
                                            'start': word_info['start'],
                                            'end': word_info['end'],
                                            'text': word_info['word'].strip()
                                        })
                                else:
                                    # Fallback на сегменты
                                    segments.append({
                                        'start': segment['start'],
                                        'end': segment['end'],
                                        'text': segment['text']
                                    })
                        
                        logger.info(f"✅ Локальная транскрипция успешна: {len(transcript_text)} символов, {len(segments)} сегментов (пословно)")
                        logger.info(f"Первые 100 символов: {transcript_text[:100]}")
                        logger.info(f"=== КОНЕЦ ТРАНСКРИПЦИИ ===")
                        video.close()  # Закрываем видео после транскрипции
                        return transcript_text, segments
                        
                    except ImportError as import_err:
                        logger.error(f"❌ Библиотека whisper не установлена: {import_err}")
                        logger.error("Установите: pip install openai-whisper")
                        logger.warning("⚠️ Продолжаю без субтитров...")
                        if os.path.exists(audio_path):
                            os.remove(audio_path)
                        video.close()
                        logger.info(f"=== КОНЕЦ ТРАНСКРИПЦИИ (БЕЗ РЕЗУЛЬТАТА) ===")
                        return "", []
                    except Exception as local_error:
                        logger.error(f"❌ Ошибка при локальной транскрипции: {local_error}")
                        import traceback
                        logger.error(traceback.format_exc())
                        if os.path.exists(audio_path):
                            os.remove(audio_path)
                        video.close()
                        logger.info(f"=== КОНЕЦ ТРАНСКРИПЦИИ (БЕЗ РЕЗУЛЬТАТА) ===")
                        return "", []
                
                # Попытка использовать Whisper API для OpenAI
                try:
                    logger.info("Использую Whisper API OpenAI...")
                    with open(audio_path, 'rb') as audio_file:
                        logger.info("OpenAI провайдер, использую полный формат с пословными метками")
                        transcript = self.client.audio.transcriptions.create(
                            model="whisper-1",
                            file=audio_file,
                            response_format="verbose_json",
                            timestamp_granularities=["word"]
                        )
                    
                    # Удаляем временный аудио файл
                    os.remove(audio_path)
                    
                    # Формируем текст с временными метками
                    transcript_text = transcript.text if hasattr(transcript, 'text') else str(transcript)
                    segments = []
                    
                    # Извлекаем пословные метки если доступны
                    if hasattr(transcript, 'words') and transcript.words:
                        logger.info("Используем пословные метки из API")
                        for word_info in transcript.words:
                            segments.append({
                                'start': word_info['start'],
                                'end': word_info['end'],
                                'text': word_info['word'].strip()
                            })
                    elif hasattr(transcript, 'segments'):
                        logger.info("Используем сегменты из API (пословные метки недоступны)")
                        for segment in transcript.segments:
                            segments.append({
                                'start': segment['start'],
                                'end': segment['end'],
                                'text': segment['text']
                            })
                    
                    logger.info(f"✅ Транскрипция через API успешна: {len(transcript_text)} символов, {len(segments)} сегментов")
                    logger.info(f"=== КОНЕЦ ТРАНСКРИПЦИИ ===")
                    video.close()  # Закрываем видео после транскрипции
                    return transcript_text, segments
                    
                except Exception as api_error:
                    logger.error(f"❌ Ошибка Whisper API: {api_error}")
                    logger.warning("⚠️ Продолжаю без субтитров...")
                    if os.path.exists(audio_path):
                        os.remove(audio_path)
                    video.close()
                    logger.info(f"=== КОНЕЦ ТРАНСКРИПЦИИ (БЕЗ РЕЗУЛЬТАТА) ===")
                    return "", []
            else:
                logger.warning("❌ Видео не содержит аудио дорожки")
                video.close()
                logger.info(f"=== КОНЕЦ ТРАНСКРИПЦИИ (НЕТ АУДИО) ===")
                return "", []
                
        except Exception as e:
            logger.error(f"❌ Критическая ошибка при транскрипции аудио: {e}")
            import traceback
            logger.error(traceback.format_exc())
            try:
                video.close()
            except:
                pass
            logger.info(f"=== КОНЕЦ ТРАНСКРИПЦИИ (ОШИБКА) ===")
            return "", []
    

    
    def detect_video_layout(self, video_path):
        """Определяет наличие веб-камеры и геймплея в видео (упрощенная версия без AI)"""
        try:
            logger.info("Определяю компоновку видео...")
            
            # Получаем размеры видео
            cap = cv2.VideoCapture(video_path)
            video_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            video_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            cap.release()
            
            logger.info(f"Размер видео: {video_width}x{video_height}")
            logger.info(f"Используется стандартная обрезка по центру")
            
            # Возвращаем стандартную компоновку
            return {
                'layout': 'unknown',
                'webcam_y_start': 0,
                'webcam_y_end': 30,
                'video_width': video_width,
                'video_height': video_height
            }
            
        except Exception as e:
            logger.error(f"Ошибка при определении компоновки: {e}")
            return {
                'layout': 'unknown',
                'webcam_y_start': 0,
                'webcam_y_end': 30,
                'video_width': 1920,
                'video_height': 1080
            }
    
    def cut_video_clips_smart(self, video_path, moments_data, output_dir='output', video_title=None, add_part_number=True):
        """Нарезает видео с умной обрезкой и субтитрами"""
        os.makedirs(output_dir, exist_ok=True)
        clips_info = []
        
        try:
            from moviepy.config import change_settings
            from moviepy.video.VideoClip import TextClip
            from moviepy.video.compositing.CompositeVideoClip import CompositeVideoClip
            
            ffmpeg_path = r"C:\ffmpeg\bin\ffmpeg.exe"
            change_settings({"FFMPEG_BINARY": ffmpeg_path})
            
            # Определяем компоновку видео
            layout_info = self.detect_video_layout(video_path)
            layout = layout_info['layout']
            
            video = VideoFileClip(video_path)
            logger.info(f"Видео открыто: {video_path}")
            logger.info(f"Видео имеет аудио: {video.audio is not None}")
            if video.audio is not None:
                logger.info(f"✅ Исходное видео содержит аудио дорожку")
            else:
                logger.warning(f"⚠️ ВНИМАНИЕ: Исходное видео НЕ содержит аудио дорожку!")
            
            logger.info(f"Создаю {len(moments_data)} клипов с умной обрезкой (компоновка: {layout})")
            logger.info(f"Название видео: {video_title}")
            
            for i, moment in enumerate(moments_data):
                start_time = moment['timestamp']
                clip_duration = moment.get('duration', self.simple_clip_duration)
                end_time = min(start_time + clip_duration, video.duration)
                
                if end_time - start_time < 10:
                    logger.warning(f"Клип {i+1} слишком короткий, пропускаю")
                    continue
                
                logger.info(f"Создаю клип {i+1}/{len(moments_data)}: {start_time:.1f}с - {end_time:.1f}с")
                
                try:
                    clip = video.subclip(start_time, end_time)
                    
                    logger.info(f"Subclip создан: {start_time:.1f}с - {end_time:.1f}с")
                    logger.info(f"Subclip имеет аудио: {clip.audio is not None}")
                    
                    # Проверяем наличие аудио без вызова to_soundarray (может вызвать ошибку)
                    has_audio = clip.audio is not None
                    
                    if has_audio:
                        logger.info(f"✅ Клип {i+1} имеет аудио дорожку")
                    else:
                        logger.warning(f"⚠️ Subclip {i+1} НЕ имеет аудио дорожки")
                    
                    logger.info(f"=== ОБРАБОТКА КЛИПА {i+1} ===")
                    logger.info(f"Исходный клип: {clip.w}x{clip.h}, {clip.duration:.1f}с, аудио: {has_audio}")
                    
                    # Создаем видео с блюром для TikTok формата
                    target_height = 1920
                    target_width = 1080
                    
                    logger.info("Применяю обрезку с блюром сверху и снизу")
                    clip_resized = self._create_blurred_background(clip, target_width, target_height)
                    
                    # Сохраняем метаданные для размытия
                    needs_blur = hasattr(clip_resized, '_needs_blur_background')
                    blur_target_w = getattr(clip_resized, '_target_width', target_width)
                    blur_target_h = getattr(clip_resized, '_target_height', target_height)
                    
                    # Добавляем субтитры если есть
                    transcript_segments = moment.get('transcript_segments', [])
                    logger.info(f"Сегментов транскрипции для клипа: {len(transcript_segments)}")
                    
                    if transcript_segments:
                        logger.info("Добавляю субтитры...")
                        clip_with_subs = self._add_subtitles(clip_resized, transcript_segments, 'center')
                    else:
                        logger.warning("Нет сегментов транскрипции для субтитров")
                        clip_with_subs = clip_resized
                    
                    # Восстанавливаем метаданные размытия
                    if needs_blur:
                        clip_with_subs._needs_blur_background = True
                        clip_with_subs._target_width = blur_target_w
                        clip_with_subs._target_height = blur_target_h
                    
                    # Добавляем название видео и номер части сверху
                    if video_title:
                        if add_part_number:
                            title_text = f"{video_title}\nЧасть {i+1}"
                        else:
                            title_text = video_title
                        logger.info(f"Добавляю заголовок: {title_text}")
                        clip_with_subs = self._add_title_overlay(clip_with_subs, title_text, target_width, target_height)
                    
                    logger.info(f"После обрезки: {clip_with_subs.w}x{clip_with_subs.h}")
                    
                    # Сохраняем напрямую через ffmpeg с размытием, субтитрами и заголовком за один проход
                    output_path = os.path.abspath(os.path.join(output_dir, f'clip_{i+1}.mp4'))
                    logger.info(f"Сохраняю клип напрямую через ffmpeg в: {output_path}")
                    
                    # Создаем временный файл для промежуточного клипа
                    import tempfile
                    temp_clip_path = os.path.abspath(os.path.join(output_dir, f'temp_clip_{i+1}.mp4'))
                    
                    # ВАЖНО: Сохраняем метаданные ДО сохранения промежуточного клипа
                    needs_blur_flag = hasattr(clip_with_subs, '_needs_blur_background') and clip_with_subs._needs_blur_background
                    blur_target_w = getattr(clip_with_subs, '_target_width', target_width)
                    blur_target_h = getattr(clip_with_subs, '_target_height', target_height)
                    subtitles_data = getattr(clip_with_subs, '_subtitles', None)
                    title_text_data = getattr(clip_with_subs, '_title_text', None)
                    
                    logger.info(f"Сохранены метаданные: blur={needs_blur_flag}, subtitles={len(subtitles_data) if subtitles_data else 0}, title={bool(title_text_data)}")
                    
                    # Сохраняем промежуточный клип без обработки (быстро)
                    logger.info(f"Проверка аудио перед сохранением промежуточного клипа:")
                    logger.info(f"  clip_with_subs.audio = {clip_with_subs.audio}")
                    
                    # Используем has_audio из предыдущей проверки
                    if not has_audio:
                        logger.warning(f"⚠️ Клип {i+1} потерял аудио после обработки!")
                    
                    logger.info(f"Сохраняю промежуточный клип с аудио={has_audio}")
                    
                    # Быстрое сохранение промежуточного клипа через ffmpeg напрямую
                    try:
                        # ВАЖНО: Проверяем что аудио действительно доступно перед сохранением
                        if has_audio and clip_with_subs.audio is not None:
                            # Пробуем получить первый кадр аудио для проверки
                            try:
                                _ = clip_with_subs.audio.get_frame(0)
                                logger.info("✅ Аудио доступно и работает")
                            except Exception as audio_test_error:
                                logger.warning(f"⚠️ Аудио недоступно при тесте: {audio_test_error}")
                                has_audio = False
                                clip_with_subs = clip_with_subs.without_audio()
                        
                        # Альтернативный метод: используем прямой ffmpeg для копирования сегмента с аудио
                        if has_audio:
                            logger.info("Использую прямой ffmpeg для сохранения с аудио")
                            ffmpeg_extract_cmd = [
                                r'C:\ffmpeg\bin\ffmpeg.exe',
                                '-ss', str(start_time),
                                '-i', video_path,
                                '-t', str(end_time - start_time),
                                '-c:v', 'libx264',
                                '-preset', 'ultrafast',
                                '-crf', '23',
                                '-c:a', 'aac',
                                '-b:a', '192k',
                                '-y', temp_clip_path
                            ]
                            subprocess.run(ffmpeg_extract_cmd, check=True, capture_output=True, encoding='utf-8', errors='ignore')
                            logger.info("✅ Промежуточный клип сохранен через прямой ffmpeg с аудио")
                        else:
                            # Сохраняем без аудио через moviepy
                            clip_with_subs.write_videofile(
                                temp_clip_path,
                                codec='libx264',
                                audio=False,
                                fps=30,
                                preset='ultrafast',
                                logger=None,
                                verbose=False,
                                threads=4,
                                ffmpeg_params=['-hide_banner', '-loglevel', 'error']
                            )
                            
                    except Exception as write_error:
                        logger.error(f"Ошибка при сохранении промежуточного клипа: {write_error}")
                        import traceback
                        logger.error(traceback.format_exc())
                        # Пробуем сохранить без аудио
                        logger.warning("Пробую сохранить без аудио...")
                        has_audio = False
                        
                        clip_with_subs.write_videofile(
                            temp_clip_path,
                            codec='libx264',
                            audio=False,
                            fps=30,
                            preset='ultrafast',
                            logger=None,
                            verbose=False,
                            threads=4,
                            ffmpeg_params=['-hide_banner', '-loglevel', 'error']
                        )
                    
                    logger.info(f"Промежуточный клип сохранен: {temp_clip_path}")
                    
                    # Проверяем, что файл создан и имеет аудио
                    if os.path.exists(temp_clip_path):
                        file_size = os.path.getsize(temp_clip_path) / (1024 * 1024)
                        logger.info(f"Размер промежуточного файла: {file_size:.2f} MB")
                    
                    # Теперь применяем все эффекты через ffmpeg за один проход
                    # Строим фильтр для ffmpeg
                    vf_filters = []
                    
                    # 1. Добавляем размытый фон если нужно
                    if hasattr(clip_with_subs, '_needs_blur_background') and clip_with_subs._needs_blur_background:
                        target_w = clip_with_subs._target_width
                        target_h = clip_with_subs._target_height
                        logger.info(f"Добавляю размытый фон через ffmpeg для размера {target_w}x{target_h}")
                        
                        # Создаем размытый фон и накладываем основное видео
                        # [0:v] - входной видеопоток
                        # split - разделяем на 2 потока: [original] и [blurred]
                        # [blurred] - масштабируем и размываем для фона
                        # [original] - масштабируем основное видео
                        # overlay - накладываем основное видео на размытый фон по центру
                        vf_filters.append(
                            f"[0:v]split[original][blurred];"
                            f"[blurred]scale={target_w}:{target_h}:force_original_aspect_ratio=increase,crop={target_w}:{target_h},boxblur=20:5[bg];"
                            f"[original]scale=1380:-1[fg];"
                            f"[bg][fg]overlay=(W-w)/2:(H-h)/2[v]"
                        )
                        logger.info(f"✅ Фильтр блюра добавлен")
                    else:
                        # Если блюр не нужен, просто помечаем выходной поток как [v]
                        vf_filters.append("[0:v]null[v]")
                    
                    # 2. Добавляем субтитры если есть
                    logger.info(f"Проверка субтитров:")
                    logger.info(f"  hasattr(_subtitles) = {hasattr(clip_with_subs, '_subtitles')}")
                    if hasattr(clip_with_subs, '_subtitles'):
                        logger.info(f"  len(_subtitles) = {len(clip_with_subs._subtitles)}")
                    
                    if hasattr(clip_with_subs, '_subtitles') and clip_with_subs._subtitles:
                        logger.info(f"✅ Добавляю субтитры через ffmpeg... Количество: {len(clip_with_subs._subtitles)}")
                        srt_path = os.path.abspath(os.path.join(output_dir, f'clip_{i+1}.srt'))
                        
                        if self._create_srt_file(clip_with_subs._subtitles, srt_path):
                            logger.info(f"✅ SRT файл создан: {srt_path}")
                            
                            # Читаем первые строки SRT для проверки
                            try:
                                with open(srt_path, 'r', encoding='utf-8') as f:
                                    first_lines = [f.readline().strip() for _ in range(10)]
                                    logger.info(f"Первые строки SRT: {first_lines[:5]}")
                            except Exception as read_err:
                                logger.error(f"Не удалось прочитать SRT: {read_err}")
                            
                            # Используем абсолютный путь для Windows, экранируем правильно для ffmpeg
                            srt_path_abs = srt_path.replace('\\', '/').replace(':', '\\:')
                            
                            # ВАЖНО: Настраиваем размер шрифта и позицию субтитров
                            # FontSize=18, MarginV=50 (50px от низа экрана)
                            # Alignment=2 - по центру внизу
                            # Shadow=0 - убираем тень, Outline=2 - уменьшаем обводку
                            # Spacing=0 - минимальное расстояние между строками
                            subtitle_style = "FontName=Arial,FontSize=18,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=0,Alignment=2,MarginV=50,Spacing=0"
                            vf_filters.append(f"[v]subtitles='{srt_path_abs}':force_style='{subtitle_style}'[v]")
                            logger.info(f"✅ Фильтр субтитров добавлен: {srt_path_abs}")
                        else:
                            logger.error(f"❌ Не удалось создать SRT файл")
                    else:
                        logger.warning(f"⚠️ Нет субтитров для добавления")
                    
                    # 3. Добавляем заголовок если есть
                    if hasattr(clip_with_subs, '_title_text') and clip_with_subs._title_text:
                        title_text = clip_with_subs._title_text
                        logger.info(f"Добавляю заголовок через ffmpeg: {title_text}")
                        
                        # Разделяем заголовок и номер части
                        title_lines = title_text.split('\n')
                        main_title = title_lines[0] if len(title_lines) > 0 else ""
                        part_number = title_lines[1] if len(title_lines) > 1 else ""
                        
                        # Улучшенная логика переноса строк
                        # Для шрифта 50px на экране 1080px оптимально ~15 символов на строку
                        max_chars_per_line = 25
                        lines = []
                        
                        # Разбиваем основной заголовок на слова
                        words = main_title.split()
                        current_line = ""
                        
                        for word in words:
                            test_line = current_line + (" " if current_line else "") + word
                            if len(test_line) <= max_chars_per_line:
                                current_line = test_line
                            else:
                                if current_line:
                                    lines.append(current_line)
                                current_line = word
                        
                        if current_line:
                            lines.append(current_line)
                        
                        # Ограничиваем до 6 строк для основного заголовка
                        if len(lines) > 6:
                            lines = lines[:6]
                            logger.warning(f"Заголовок обрезан до 6 строк")
                        
                        # Добавляем номер части в конец
                        if part_number:
                            lines.append(part_number)
                        
                        logger.info(f"Заголовок разбит на {len(lines)} строк: {lines}")
                        
                        # Объединяем строки с переносом
                        title_text_wrapped = '\n'.join(lines)
                        
                        # Используем textfile вместо text для надежной поддержки многострочного текста
                        # Создаем временный файл с текстом заголовка
                        title_file_path = os.path.join(output_dir, f'clip_{i+1}_title.txt')
                        with open(title_file_path, 'w', encoding='utf-8') as f:
                            f.write(title_text_wrapped)
                        
                        # Экранируем путь к файлу для ffmpeg (Windows)
                        title_file_escaped = title_file_path.replace('\\', '/').replace(':', '\\:')
                        
                        # Используем правильный путь к шрифту для Windows (экранируем двоеточие)
                        font_path = "C\\\\:/Windows/Fonts/arialbd.ttf"
                        
                        # Размер шрифта 45, позиция y=60, используем textfile вместо text
                        vf_filters.append(f"[v]drawtext=textfile='{title_file_escaped}':fontfile={font_path}:fontsize=55:line_spacing=-10:fontcolor=#FFE680:borderw=3:bordercolor=black:x=(w-text_w)/2:y=60[v]")
                    
                    # Объединяем все фильтры с правильными метками
                    if vf_filters:
                        # Просто объединяем фильтры - они уже используют [v] как промежуточную метку
                        # Но нужно переименовать последний выход в [vout]
                        if len(vf_filters) == 1:
                            # Один фильтр - просто меняем выход на [vout]
                            vf_filter_str = vf_filters[0].replace('[v]', '[vout]', vf_filters[0].count('[v]') - 1)
                        else:
                            # Несколько фильтров - меняем только последний выход
                            modified_filters = vf_filters[:-1]  # Все кроме последнего
                            last_filter = vf_filters[-1]
                            # В последнем фильтре заменяем последнюю [v] на [vout]
                            parts = last_filter.rsplit('[v]', 1)
                            if len(parts) == 2:
                                modified_filters.append(parts[0] + '[vout]')
                            else:
                                modified_filters.append(last_filter)
                            vf_filter_str = ';'.join(modified_filters)
                    else:
                        vf_filter_str = None
                    
                    logger.info(f"=== ФИНАЛЬНАЯ ОБРАБОТКА ЧЕРЕЗ FFMPEG ===")
                    logger.info(f"Количество фильтров: {len(vf_filters)}")
                    logger.info(f"Фильтры: {vf_filter_str}")
                    logger.info(f"Аудио: {has_audio}")
                    
                    # Строим команду ffmpeg
                    ffmpeg_cmd = [r"C:\ffmpeg\bin\ffmpeg.exe", '-i', temp_clip_path]
                    
                    if vf_filter_str:
                        ffmpeg_cmd.extend(['-filter_complex', vf_filter_str])
                        # Маппим выходной видео поток [vout]
                        ffmpeg_cmd.extend(['-map', '[vout]'])
                    else:
                        ffmpeg_cmd.extend(['-map', '0:v'])
                    
                    ffmpeg_cmd.extend([
                        '-c:v', 'libx264',
                        '-preset', 'medium',
                        '-crf', '28',  # Увеличено с 26 до 28 для меньшего размера
                        '-maxrate', '1500k',  # Снижено с 2000k до 1500k
                        '-bufsize', '3000k',  # Снижено с 4000k до 3000k
                        '-threads', '4'
                    ])
                    
                    if has_audio:
                        logger.info("✅ Добавляю аудио кодек в команду ffmpeg")
                        ffmpeg_cmd.extend(['-map', '0:a', '-c:a', 'aac', '-b:a', '192k'])  # Высокое качество звука
                    else:
                        logger.warning("⚠️ Отключаю аудио в команде ffmpeg")
                        ffmpeg_cmd.append('-an')
                    
                    ffmpeg_cmd.extend(['-y', output_path])
                    
                    logger.info(f"Команда ffmpeg: {' '.join(ffmpeg_cmd)}")
                    
                    # Выполняем ffmpeg
                    try:
                        logger.info(f"Запускаю ffmpeg...")
                        result = subprocess.run(ffmpeg_cmd, check=True, capture_output=True, encoding='utf-8', errors='ignore')
                        logger.info(f"✅ Клип обработан через ffmpeg за один проход")
                        
                        # Проверяем финальный файл
                        if os.path.exists(output_path):
                            final_size = os.path.getsize(output_path) / (1024 * 1024)
                            logger.info(f"✅ Финальный файл создан: {output_path} ({final_size:.2f} MB)")
                        
                        # Удаляем временные файлы
                        if os.path.exists(temp_clip_path):
                            os.remove(temp_clip_path)
                        if hasattr(clip_with_subs, '_subtitles') and clip_with_subs._subtitles:
                            srt_path = os.path.join(output_dir, f'clip_{i+1}.srt')
                            if os.path.exists(srt_path):
                                os.remove(srt_path)
                        # Удаляем временный файл с заголовком
                        if hasattr(clip_with_subs, '_title_text') and clip_with_subs._title_text:
                            title_file_path = os.path.join(output_dir, f'clip_{i+1}_title.txt')
                            if os.path.exists(title_file_path):
                                os.remove(title_file_path)
                    except subprocess.CalledProcessError as ffmpeg_error:
                        logger.error(f"Ошибка ffmpeg: {ffmpeg_error}")
                        logger.error(f"STDERR: {ffmpeg_error.stderr}")
                        # Используем промежуточный файл как результат
                        if os.path.exists(temp_clip_path):
                            os.rename(temp_clip_path, output_path)
                        # Удаляем временный файл с заголовком при ошибке
                        if hasattr(clip_with_subs, '_title_text') and clip_with_subs._title_text:
                            title_file_path = os.path.join(output_dir, f'clip_{i+1}_title.txt')
                            if os.path.exists(title_file_path):
                                os.remove(title_file_path)
                    except Exception as ffmpeg_error:
                        logger.error(f"Ошибка ffmpeg: {ffmpeg_error}")
                        if os.path.exists(temp_clip_path):
                            os.rename(temp_clip_path, output_path)
                        # Удаляем временный файл с заголовком при ошибке
                        if hasattr(clip_with_subs, '_title_text') and clip_with_subs._title_text:
                            title_file_path = os.path.join(output_dir, f'clip_{i+1}_title.txt')
                            if os.path.exists(title_file_path):
                                os.remove(title_file_path)
                    
                    clips_info.append({
                        'path': output_path,
                        'title': moment.get('title', f"Клип {i+1}"),
                        'description': moment.get('description', ''),
                        'score': moment.get('score', 5)
                    })
                    
                    # Закрываем клипы
                    try:
                        if clip_with_subs != clip_resized:
                            clip_with_subs.close()
                        clip_resized.close()
                        clip.close()
                    except:
                        pass
                    
                    logger.info(f"✅ Клип {i+1} создан успешно: {output_path}")
                    logger.info(f"=== КОНЕЦ ОБРАБОТКИ КЛИПА {i+1} ===\n")
                    
                except Exception as clip_error:
                    logger.error(f"Ошибка при создании клипа {i+1}: {clip_error}")
                    import traceback
                    logger.error(traceback.format_exc())
                    continue
            
            video.close()
            
        except Exception as e:
            logger.error(f"Ошибка при нарезке видео: {e}")
            import traceback
            logger.error(traceback.format_exc())
        
        return clips_info
    
    def _create_blurred_background(self, clip, target_width, target_height):
        """Создает видео с блюром сверху и снизу для TikTok формата (через ffmpeg)"""
        logger.info(f"=== СОЗДАНИЕ ВИДЕО С БЛЮРОМ ===")
        logger.info(f"Исходный размер: {clip.w}x{clip.h}")
        logger.info(f"Целевой размер: {target_width}x{target_height}")
        
        # Сохраняем аудио перед resize
        original_audio = clip.audio
        
        # Просто масштабируем видео на всю ширину
        # Размытие будет применено через ffmpeg при сохранении
        main_clip = clip.resize(width=target_width)
        
        # Восстанавливаем аудио после resize (resize может потерять аудио)
        if original_audio is not None:
            main_clip = main_clip.set_audio(original_audio)
            logger.info(f"Аудио восстановлено после resize")
        
        logger.info(f"Размер клипа после масштабирования: {main_clip.w}x{main_clip.h}")
        
        # Помечаем клип для обработки через ffmpeg
        main_clip._needs_blur_background = True
        main_clip._target_width = target_width
        main_clip._target_height = target_height
        
        logger.info(f"Клип подготовлен для размытия через ffmpeg")
        logger.info(f"=== КОНЕЦ СОЗДАНИЯ ВИДЕО С БЛЮРОМ ===")
        
        return main_clip
    
    def _crop_center(self, clip, target_width, target_height):
        """Обычная обрезка по центру"""
        aspect_ratio = clip.w / clip.h
        target_aspect = target_width / target_height
        
        if aspect_ratio > target_aspect:
            clip_resized = clip.resize(height=target_height)
            clip_resized = clip_resized.crop(
                x_center=clip_resized.w/2,
                width=target_width,
                height=target_height
            )
        else:
            clip_resized = clip.resize(width=target_width)
            if clip_resized.h > target_height:
                clip_resized = clip_resized.crop(
                    y_center=clip_resized.h/2,
                    width=target_width,
                    height=target_height
                )
        
        return clip_resized
    
    def _crop_webcam_gameplay(self, clip, target_width, target_height, layout_info):
        """Обрезка для видео с веб-камерой и геймплеем: камера сверху, геймплей снизу"""
        # Получаем координаты веб-камеры из AI анализа
        webcam_y_start_percent = layout_info.get('webcam_y_start', 0)
        webcam_y_end_percent = layout_info.get('webcam_y_end', 30)
        
        logger.info(f"=== ОБРЕЗКА С ВЕБ-КАМЕРОЙ ===")
        logger.info(f"Исходный размер клипа: {clip.w}x{clip.h}")
        logger.info(f"Целевой размер: {target_width}x{target_height}")
        logger.info(f"Координаты веб-камеры из AI: Y {webcam_y_start_percent}% - {webcam_y_end_percent}%")
        
        # ПРОСТАЯ ЛОГИКА: масштабируем по ширине и берем верхнюю часть
        # Это гарантирует что веб-камера (обычно сверху) останется видимой
        clip_resized = clip.resize(width=target_width)
        logger.info(f"После масштабирования по ширине: {clip_resized.w}x{clip_resized.h}")
        
        if clip_resized.h > target_height:
            # Берем верхнюю часть видео (где веб-камера)
            clip_resized = clip_resized.crop(
                y1=0,
                y2=target_height,
                width=target_width,
                height=target_height
            )
            logger.info(f"Обрезано сверху: 0px - {target_height}px")
        else:
            logger.info(f"Масштабирование не требуется, высота подходит")
        
        logger.info(f"Финальный размер: {clip_resized.w}x{clip_resized.h}")
        logger.info(f"=== КОНЕЦ ОБРЕЗКИ ===")
        
        return clip_resized
    
    def _crop_webcam_centered(self, clip, target_width, target_height):
        """Обрезка для видео только с веб-камерой: камера по центру"""
        # Просто обрезаем по центру без блюра
        return self._crop_center(clip, target_width, target_height)
    
    def _create_srt_file(self, transcript_segments, output_path):
        """Создает SRT файл с субтитрами"""
        try:
            srt_content = []
            for idx, segment in enumerate(transcript_segments, 1):
                start_time = self._format_srt_time(segment['start'])
                end_time = self._format_srt_time(segment['end'])
                text = segment['text'].strip()
                
                srt_content.append(f"{idx}")
                srt_content.append(f"{start_time} --> {end_time}")
                srt_content.append(text)
                srt_content.append("")  # Пустая строка между субтитрами
            
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(srt_content))
            
            # Проверяем что файл создан и читаем первые строки
            if os.path.exists(output_path):
                file_size = os.path.getsize(output_path)
                logger.info(f"✅ SRT файл создан: {output_path} ({file_size} байт)")
                
                # Читаем первые 10 строк для проверки
                with open(output_path, 'r', encoding='utf-8') as f:
                    first_lines = [f.readline().strip() for _ in range(10)]
                    logger.info(f"Первые строки SRT: {first_lines[:5]}")
                
                return True
            else:
                logger.error(f"❌ SRT файл не создан: {output_path}")
                return False
                
        except Exception as e:
            logger.error(f"❌ Ошибка создания SRT файла: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return False
    
    def _format_srt_time(self, seconds):
        """Форматирует время в формат SRT (HH:MM:SS,mmm)"""
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        millis = int((seconds % 1) * 1000)
        return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"
    
    def _add_subtitles(self, clip, transcript_segments, position='center'):
        """Добавляет субтитры к клипу через ffmpeg (без ImageMagick)"""
        try:
            logger.info(f"=== ДОБАВЛЕНИЕ СУБТИТРОВ ===")
            logger.info(f"Количество сегментов: {len(transcript_segments)}")
            logger.info(f"Позиция: {position}")
            
            if not transcript_segments:
                logger.warning("Нет сегментов для субтитров")
                return clip
            
            # Возвращаем клип с метаданными субтитров
            # Субтитры будут добавлены при сохранении через ffmpeg
            clip._subtitles = transcript_segments
            clip._subtitle_position = position
            
            logger.info(f"Подготовлено {len(transcript_segments)} сегментов субтитров для добавления через ffmpeg")
            logger.info(f"=== КОНЕЦ ДОБАВЛЕНИЯ СУБТИТРОВ ===")
            return clip
                
        except Exception as e:
            logger.error(f"Критическая ошибка при подготовке субтитров: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return clip
    
    def _add_title_overlay(self, clip, title_text, target_width, target_height):
        """Добавляет название видео и номер части сверху светло-желтым цветом"""
        try:
            logger.info(f"=== ДОБАВЛЕНИЕ ЗАГОЛОВКА ===")
            logger.info(f"Текст заголовка: {title_text}")
            
            # Сохраняем информацию о заголовке в метаданных клипа
            # Заголовок будет добавлен через ffmpeg при сохранении
            clip._title_text = title_text
            
            logger.info(f"Заголовок подготовлен для добавления через ffmpeg")
            logger.info(f"=== КОНЕЦ ДОБАВЛЕНИЯ ЗАГОЛОВКА ===")
            
            return clip
            
        except Exception as e:
            logger.error(f"Ошибка при добавлении заголовка: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return clip
    
    def process_video_simple(self, video_path, video_title=None):
        """Обычная нарезка видео по 3 минуты с субтитрами"""
        logger.info(f"Начинаю обычную нарезку видео: {video_path}")
        logger.info(f"Название видео: {video_title}")
        
        # Извлекаем аудио и транскрибируем речь для субтитров
        transcript_text, transcript_segments = self.extract_audio_transcript(video_path)
        
        if transcript_text:
            logger.info(f"Транскрипция для субтитров: {len(transcript_text)} символов, {len(transcript_segments)} сегментов речи")
        else:
            logger.warning("Видео без речи или транскрипция не удалась")
        
        # Получаем длительность видео
        video = VideoFileClip(video_path)
        duration = video.duration
        video.close()
        
        logger.info(f"Длительность видео: {duration:.2f} сек ({duration/60:.2f} минут)")
        logger.info(f"Длительность одного клипа: {self.simple_clip_duration} сек ({self.simple_clip_duration/60:.2f} минут)")
        
        # Вычисляем ожидаемое количество клипов
        expected_clips = int(duration / self.simple_clip_duration)
        if duration % self.simple_clip_duration >= 30:
            expected_clips += 1
        logger.info(f"Ожидаемое количество клипов: {expected_clips}")
        
        # Создаем моменты каждые 3 минуты
        moments = []
        current_time = 0
        clip_num = 1
        
        while current_time < duration:
            end_time = min(current_time + self.simple_clip_duration, duration)
            clip_duration = end_time - current_time
            
            logger.info(f"Обрабатываю клип {clip_num}: {current_time:.1f}с - {end_time:.1f}с (длительность: {clip_duration:.1f}с)")
            
            # Если остаток меньше 30 секунд, пропускаем
            if clip_duration < 30:
                logger.warning(f"Клип {clip_num} слишком короткий ({clip_duration:.1f}с < 30с), пропускаю")
                break
            
            clip_segments = self._get_segments_for_timerange(transcript_segments, current_time, end_time)
            logger.info(f"Клип {clip_num}: {current_time:.1f}с - {end_time:.1f}с, сегментов субтитров: {len(clip_segments)}")
            
            moments.append({
                'timestamp': current_time,
                'score': 5,
                'type': 'simple',
                'description': f'Фрагмент {clip_num}',
                'title': f'Часть {clip_num}',
                'transcript_segments': clip_segments
            })
            
            current_time = end_time
            clip_num += 1
        
        logger.info(f"Создано {len(moments)} фрагментов по 3 минуты (ожидалось: {expected_clips})")
        
        # Создаем клипы с умной обрезкой и субтитрами
        clips_info = self.cut_video_clips_smart(video_path, moments, video_title=video_title)
        
        if not clips_info:
            logger.error("Не удалось создать клипы")
            return [], "❌ Ошибка при создании клипов"
        
        summary = f"✂️ Видео нарезано на {len(clips_info)} фрагментов по 3 минуты с субтитрами!"
        return clips_info, summary
    
    def _get_segments_for_timerange(self, transcript_segments, start_time, end_time):
        """Получает сегменты транскрипции для заданного временного диапазона и группирует по 3 слова"""
        segments = []
        for seg in transcript_segments:
            # Проверяем пересечение сегмента с временным диапазоном
            if seg['end'] > start_time and seg['start'] < end_time:
                # Корректируем время относительно начала клипа
                segment_start = max(0, seg['start'] - start_time)
                segment_end = min(end_time - start_time, seg['end'] - start_time)
                
                segments.append({
                    'start': segment_start,
                    'end': segment_end,
                    'text': seg['text']
                })
        
        # Группируем сегменты по 1 слову (как в TikTok)
        grouped_segments = self._group_segments_by_words(segments, words_per_group=1)
        
        logger.info(f"Найдено {len(segments)} исходных сегментов, сгруппировано в {len(grouped_segments)} групп по 3 слова для диапазона {start_time:.1f}с - {end_time:.1f}с")
        return grouped_segments
    
    def _group_segments_by_words(self, segments, words_per_group=3):
        """Группирует сегменты субтитров по N слов"""
        if not segments:
            return []
        
        grouped = []
        current_words = []
        current_start = None
        current_end = None
        
        for seg in segments:
            words = seg['text'].strip().split()
            
            for word in words:
                if not current_words:
                    current_start = seg['start']
                
                current_words.append(word)
                current_end = seg['end']
                
                # Когда накопили нужное количество слов, создаем группу
                if len(current_words) >= words_per_group:
                    grouped.append({
                        'start': current_start,
                        'end': current_end,
                        'text': ' '.join(current_words)
                    })
                    current_words = []
                    current_start = None
                    current_end = None
        
        # Добавляем оставшиеся слова если есть
        if current_words:
            grouped.append({
                'start': current_start,
                'end': current_end,
                'text': ' '.join(current_words)
            })
        
        return grouped
    
    def process_video(self, video_path, video_title=None):
        """Полный цикл обработки видео - нарезка по 3 минуты с субтитрами"""
        return self.process_video_simple(video_path, video_title=video_title)
    
    def process_video_full(self, video_path, video_title=None):
        """Обработка видео целиком с субтитрами и названием (без нарезки)"""
        logger.info(f"Начинаю обработку видео целиком (без нарезки): {video_path}")
        logger.info(f"Название видео: {video_title}")
        
        # Извлекаем аудио и транскрибируем речь для субтитров
        transcript_text, transcript_segments = self.extract_audio_transcript(video_path)
        
        if transcript_text:
            logger.info(f"Транскрипция для субтитров: {len(transcript_text)} символов, {len(transcript_segments)} сегментов речи")
        else:
            logger.warning("Видео без речи или транскрипция не удалась")
        
        # Получаем длительность видео
        video = VideoFileClip(video_path)
        duration = video.duration
        video.close()
        
        logger.info(f"Длительность видео: {duration:.2f} сек ({duration/60:.2f} минут)")
        
        # Создаем один момент для всего видео
        moments = [{
            'timestamp': 0,
            'duration': duration,
            'score': 5,
            'type': 'full',
            'description': video_title or 'Видео',
            'title': video_title or 'Видео',
            'transcript_segments': transcript_segments
        }]
        
        logger.info(f"Создан момент для полного видео: 0с - {duration:.1f}с")
        
        # Создаем клип с умной обрезкой и субтитрами (без номера части)
        clips_info = self.cut_video_clips_smart(
            video_path, 
            moments, 
            video_title=video_title,
            add_part_number=False  # Отключаем нумерацию частей
        )
        
        if not clips_info:
            logger.error("Не удалось создать видео")
            return [], "❌ Ошибка при обработке видео"
        
        summary = f"✅ Видео обработано с субтитрами и названием!"
        return clips_info, summary
