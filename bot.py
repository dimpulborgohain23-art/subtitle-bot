import logging
import os
import re
import subprocess
import yt_dlp
import json

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, filters, CallbackQueryHandler

# Bot token from user input
BOT_TOKEN = '8695865395:AAGtJ4pFNWw6E15vyPVi66dX3YwFhXRbiqE'

# Enable logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

async def start(update: Update, context) -> None:
    """Send a message when the command /start is issued."""
    user = update.effective_user
    await update.message.reply_html(
        f"Hi {user.mention_html()}!\n\nI'm a bot that can extract subtitle tracks from videos. "
        "Send me a video URL (YouTube, direct link, etc.) or upload a video file."
    )

async def help_command(update: Update, context) -> None:
    """Send a message when the command /help is issued."""
    await update.message.reply_text("Send me a video URL or upload a video file to extract subtitles.")

async def handle_message(update: Update, context) -> None:
    """Handle incoming messages, checking for video URLs or files."""
    if update.message.text:
        url = update.message.text
        if re.match(r'^(https?|ftp)://[^\t\r\n ]+$', url):
            await update.message.reply_text(f"Received URL: {url}. Processing...")
            await process_url(update, context, url)
        else:
            await update.message.reply_text("Please send a valid video URL or upload a video file.")
    elif update.message.video:
        await update.message.reply_text("Received video file. Processing...")
        await process_video_file(update, context)
    else:
        await update.message.reply_text("I can only process video URLs or video files.")

async def process_url(update: Update, context, url: str) -> None:
    """Extract subtitles from a given URL using yt-dlp."""
    try:
        ydl_opts = {
            'listsubtitles': True,
            'skip_download': True,
            'quiet': True,
            'no_warnings': True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            video_title = info.get('title', 'video')
            subtitles = info.get('subtitles', {})

        if not subtitles:
            await update.message.reply_text("No subtitles found for this video.")
            return

        keyboard = []
        for lang_code, lang_subtitles in subtitles.items():
            for sub_format in lang_subtitles:
                if sub_format['ext'] == 'srv3': # Prioritize srv3 (YouTube's format) if available
                    keyboard.append([InlineKeyboardButton(f"{lang_code} (srv3)", callback_data=f"url_sub_{url}_{lang_code}_srv3")])
                elif sub_format['ext'] == 'vtt':
                    keyboard.append([InlineKeyboardButton(f"{lang_code} (vtt)", callback_data=f"url_sub_{url}_{lang_code}_vtt")])
                elif sub_format['ext'] == 'ass':
                    keyboard.append([InlineKeyboardButton(f"{lang_code} (ass)", callback_data=f"url_sub_{url}_{lang_code}_ass")])
                elif sub_format['ext'] == 'srt':
                    keyboard.append([InlineKeyboardButton(f"{lang_code} (srt)", callback_data=f"url_sub_{url}_{lang_code}_srt")])

        if not keyboard:
            await update.message.reply_text("No downloadable subtitle formats found for this video.")
            return

        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text(f"Found subtitles for '{video_title}'. Please choose a language:", reply_markup=reply_markup)

    except Exception as e:
        logger.error(f"Error processing URL {url}: {e}")
        await update.message.reply_text(f"An error occurred while processing the URL: {e}")

async def process_video_file(update: Update, context) -> None:
    """Download video file and extract subtitles using ffmpeg."""
    file_id = update.message.video.file_id
    new_file = await context.bot.get_file(file_id)
    video_path = f"downloads/{file_id}.mp4"
    os.makedirs('downloads', exist_ok=True)
    await new_file.download_to_drive(video_path)

    try:
        # Get available subtitle tracks using ffprobe
        cmd = [
            'ffprobe',
            '-v', 'error',
            '-select_streams', 's',
            '-show_entries', 'stream=index:stream_tags=language',
            '-of', 'json',
            video_path
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        streams_info = json.loads(result.stdout)
        subtitle_tracks = streams_info.get('streams', [])

        if not subtitle_tracks:
            await update.message.reply_text("No subtitle tracks found in the video file.")
            os.remove(video_path)
            return

        keyboard = []
        for track in subtitle_tracks:
            lang = track.get('tags', {}).get('language', f"track_{track['index']}")
            keyboard.append([InlineKeyboardButton(f"{lang} (track {track['index']})", callback_data=f"file_sub_{video_path}_{track['index']}_{lang}")])

        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text("Found subtitle tracks. Please choose one to extract:", reply_markup=reply_markup)

    except Exception as e:
        logger.error(f"Error processing video file {video_path}: {e}")
        await update.message.reply_text(f"An error occurred while processing the video file: {e}")
    finally:
        # Clean up the downloaded video file after processing
        os.remove(video_path)

async def button(update: Update, context) -> None:
    """Parses the CallbackQuery and updates the message text."""
    query = update.callback_query
    await query.answer()

    data = query.data.split('_')
    source_type = data[0]

    if source_type == 'url':
        _, _, url, lang_code, sub_format = data
        await query.edit_message_text(text=f"Extracting {lang_code} subtitles ({sub_format}) from URL...")
        await extract_url_subtitle(update, context, url, lang_code, sub_format)
    elif source_type == 'file':
        _, _, video_path, track_index, lang = data
        await query.edit_message_text(text=f"Extracting {lang} subtitles (track {track_index}) from video file...")
        await extract_file_subtitle(update, context, video_path, int(track_index))

async def extract_url_subtitle(update: Update, context, url: str, lang_code: str, sub_format: str) -> None:
    """Download and send the selected subtitle from a URL."""
    try:
        output_filename = f"downloads/{os.path.basename(url).split('?')[0]}.{lang_code}.srt"
        ydl_opts = {
            'writesubtitles': True,
            'subtitleslangs': [lang_code],
            'subtitlesformat': 'srt',
            'skip_download': True,
            'outtmpl': output_filename,
            'quiet': True,
            'no_warnings': True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])

        if os.path.exists(output_filename):
            await context.bot.send_document(chat_id=update.effective_chat.id, document=open(output_filename, 'rb'))
            os.remove(output_filename)
        else:
            await update.effective_message.reply_text(f"Failed to extract {lang_code} subtitles in SRT format.")

    except Exception as e:
        logger.error(f"Error extracting URL subtitle {url} ({lang_code}): {e}")
        await update.effective_message.reply_text(f"An error occurred during subtitle extraction: {e}")

async def extract_file_subtitle(update: Update, context, video_path: str, track_index: int) -> None:
    """Extract and send the selected subtitle from a video file."""
    output_filename = f"{video_path}.track{track_index}.srt"
    try:
        cmd = [
            'ffmpeg',
            '-i', video_path,
            '-map', f'0:s:{track_index}',
            output_filename
        ]
        subprocess.run(cmd, check=True, capture_output=True)

        if os.path.exists(output_filename):
            await context.bot.send_document(chat_id=update.effective_chat.id, document=open(output_filename, 'rb'))
            os.remove(output_filename)
        else:
            await update.effective_message.reply_text(f"Failed to extract subtitle track {track_index} in SRT format.")

    except subprocess.CalledProcessError as e:
        logger.error(f"FFmpeg error extracting subtitle from {video_path}: {e.stderr.decode()}")
        await update.effective_message.reply_text(f"FFmpeg error during subtitle extraction: {e.stderr.decode()}")
    except Exception as e:
        logger.error(f"Error extracting file subtitle {video_path} (track {track_index}): {e}")
        await update.effective_message.reply_text(f"An error occurred during subtitle extraction: {e}")
    finally:
        if os.path.exists(video_path):
            os.remove(video_path) # Clean up the downloaded video file

import json

def main() -> None:
    """Start the bot."""
    application = Application.builder().token(BOT_TOKEN).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND | filters.VIDEO, handle_message))
    application.add_handler(CallbackQueryHandler(button))

    application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == '__main__':
    main()
