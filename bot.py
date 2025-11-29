import os
import json
import sqlite3
from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, ContextTypes, ConversationHandler, filters
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("TOKEN")

# === FSM состояния ===
CHOOSING_CHARACTER, CHATTING = range(2)

# === Загрузка данных персонажей и диалогов ===
with open("data/characters.json", encoding="utf-8") as f:
    characters = json.load(f)

with open("data/dialogues.json", encoding="utf-8") as f:
    dialogues_data = json.load(f)

# Преобразуем диалоги в нужный формат
dialogues = {}
for char_id, dialogue_list in dialogues_data.items():
    dialogues[char_id] = {}
    for dialogue in dialogue_list:
        dialogues[char_id][dialogue["id"]] = dialogue

# === Временное хранилище состояния пользователя ===
users_state = {}


class DatabaseManager:
    def __init__(self):
        self.conn = sqlite3.connect('dating_sim.db', check_same_thread=False)
        self.create_tables()
        self.migrate_database()

    def migrate_database(self):
        """Автоматическое обновление структуры БД"""
        try:
            # Проверяем существование колонки
            cursor = self.conn.execute('PRAGMA table_info(user_progress)')
            columns = [column[1] for column in cursor.fetchall()]

            if 'current_dialogue_id' not in columns:
                self.conn.execute('ALTER TABLE user_progress ADD COLUMN current_dialogue_id TEXT')
                self.conn.commit()
                print("✅ База данных успешно обновлена!")

        except Exception as e:
            print(f"⚠️ Ошибка миграции: {e}")

    def create_tables(self):
        # Таблица пользователей
        self.conn.execute('''
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                registration_date TEXT,
                completed_finn BOOLEAN DEFAULT FALSE,
                unlocked_levushka BOOLEAN DEFAULT TRUE
            )
        ''')

        # Таблица прогресса по персонажам
        self.conn.execute('''
            CREATE TABLE IF NOT EXISTS user_progress (
                user_id INTEGER,
                character_id INTEGER,
                affection INTEGER DEFAULT 0,
                current_step INTEGER DEFAULT 0,
                current_dialogue_id TEXT,
                completed BOOLEAN DEFAULT FALSE,
                PRIMARY KEY (user_id, character_id)
            )
        ''')
        self.conn.commit()

    def save_user_progress(self, user_id: int, character_id: int, affection: int, step: int, current_dialogue_id=None):
        # Сохраняем ID текущего диалога для ветвления
        char_dialogues = dialogues.get(str(character_id), {})
        current_dialogue = char_dialogues.get(current_dialogue_id, {}) if current_dialogue_id else {}
        completed = not current_dialogue_id or not current_dialogue.get("options")

        self.conn.execute('''
            INSERT OR REPLACE INTO user_progress 
            (user_id, character_id, affection, current_step, current_dialogue_id, completed)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (user_id, character_id, affection, step, current_dialogue_id, completed))

        self.conn.commit()

    def get_user_progress(self, user_id: int, character_id: int):
        cursor = self.conn.execute('''
            SELECT affection, current_step, current_dialogue_id, completed 
            FROM user_progress 
            WHERE user_id = ? AND character_id = ?
        ''', (user_id, character_id))
        result = cursor.fetchone()
        if result:
            return result

        # Возвращаем значения по умолчанию
        char_dialogues = dialogues.get(str(character_id), {})
        first_dialogue_id = list(char_dialogues.keys())[0] if char_dialogues else None
        return (0, 0, first_dialogue_id, False)

    def is_levushka_unlocked(self, user_id: int):
        """Проверяет, доступен ли Лёвушка (теперь всегда True)"""
        return True

    def unlock_levushka(self, user_id: int):
        """Теперь не нужен, но оставим для совместимости"""
        pass


# Инициализация БД
db = DatabaseManager()


# === Клавиатуры ===
def character_keyboard():
    keyboard = []
    for char in characters:
        keyboard.append([char["name"]])
    return ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)


def dialogue_keyboard(options):
    # Преобразуем варианты ответов в формат для клавиатуры
    if isinstance(options, list):
        keyboard = [[option] for option in options]
    else:
        keyboard = [[options]]
    return ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)


# === Команды ===
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id

    # Вступительное сообщение
    welcome_text = """
✨ *Добро пожаловать в мир любви и приключений!* ✨

Здесь тебя ждут незабываемые встречи, искренние чувства и судьбоносные решения...

Каждая история - это уникальный путь, полный неожиданных поворотов и трогательных моментов.

Готов найти свою судьбу? 💫
    """

    await update.message.reply_text(welcome_text, parse_mode='Markdown')

    # Небольшая пауза перед показом персонажей
    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action='typing')

    # Показываем фото персонажей
    try:
        with open("images/finn.png", "rb") as photo:
            await update.message.reply_photo(photo=photo,
                                             caption="🤵 *Финн* - умный финансист с золотым сердцем\n\nЕго разум - его главное оружие, но за строгим костюмом скрывается романтичная душа",
                                             parse_mode='Markdown')
    except FileNotFoundError:
        await update.message.reply_text("🤵 *Финн* - умный финансист с золотым сердцем")

    try:
        with open("images/levushka.jpg", "rb") as photo:
            await update.message.reply_photo(photo=photo,
                                             caption="👩 *Лёвушка* - загадочная незнакомка с прекрасным чувством юмора\n\nЕё улыбка скрывает тайну, а шутки - намёк на что-то большее...",
                                             parse_mode='Markdown')
    except FileNotFoundError:
        await update.message.reply_text("👩 *Лёвушка* - загадочная незнакомка с прекрасным чувством юмора")

    # Выбор персонажа
    choose_text = """
🎭 *Кто же станет твоей судьбой?*

Выбери персонажа, который откроет тебе своё сердце:
    """

    await update.message.reply_text(
        choose_text,
        reply_markup=character_keyboard(),
        parse_mode='Markdown'
    )
    return CHOOSING_CHARACTER


# === Выбор персонажа ===
async def choose_character(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    chosen_name = update.message.text

    for char in characters:
        if char["name"] == chosen_name:
            # Загружаем сохраненный прогресс
            saved_progress = db.get_user_progress(user_id, char["id"])

            # Сохраняем выбор персонажа
            users_state[user_id] = {
                "character": char,
                "affection": saved_progress[0],
                "current_dialogue_id": saved_progress[2]
            }

            char_id = char["id"]
            current_dialogue_id = users_state[user_id]["current_dialogue_id"]

            # Если нет сохраненного диалога, берем первый
            if not current_dialogue_id:
                char_dialogues = dialogues.get(str(char_id), {})
                if char_dialogues:
                    current_dialogue_id = list(char_dialogues.keys())[0]
                    users_state[user_id]["current_dialogue_id"] = current_dialogue_id

            # Проверяем, не завершен ли уже диалог
            if saved_progress[3]:  # completed
                await update.message.reply_text(
                    "Ты уже завершил общение с этим персонажем! Начни заново с /start"
                )
                users_state.pop(user_id, None)
                return ConversationHandler.END

            if current_dialogue_id and current_dialogue_id in dialogues.get(str(char_id), {}):
                dialogue_to_show = dialogues[str(char_id)][current_dialogue_id]

                await update.message.reply_text(
                    dialogue_to_show["text"],
                    reply_markup=dialogue_keyboard(dialogue_to_show["options"])
                )
                return CHATTING
            else:
                await update.message.reply_text("Ошибка: диалог не найден. Начни заново с /start")
                users_state.pop(user_id, None)
                return ConversationHandler.END

    await update.message.reply_text("Пожалуйста, выбери персонажа из предложенных вариантов")
    return CHOOSING_CHARACTER


# === Обработка диалога ===
async def chat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    user_choice = update.message.text
    state = users_state.get(user_id)

    if not state:
        await update.message.reply_text("Сначала выбери персонажа командой /start")
        return ConversationHandler.END

    char_id = state["character"]["id"]
    current_dialogue_id = state.get("current_dialogue_id")

    if not current_dialogue_id:
        # Если нет текущего диалога, берем первый
        char_dialogues = dialogues.get(str(char_id), {})
        if char_dialogues:
            current_dialogue_id = list(char_dialogues.keys())[0]
            state["current_dialogue_id"] = current_dialogue_id
        else:
            await update.message.reply_text("Ошибка: диалоги не найдены")
            users_state.pop(user_id, None)
            return ConversationHandler.END

    current_dialogue = dialogues[str(char_id)][current_dialogue_id]

    if user_choice in current_dialogue["options"]:
        # Обновляем очки
        state["affection"] += current_dialogue["points"].get(user_choice, 0)

        # Определяем следующий диалог
        next_dialogue_id = current_dialogue["next"].get(user_choice)

        if next_dialogue_id and next_dialogue_id in dialogues[str(char_id)]:
            state["current_dialogue_id"] = next_dialogue_id
            next_dialogue = dialogues[str(char_id)][next_dialogue_id]

            # Сохраняем прогресс
            db.save_user_progress(user_id, char_id, state["affection"], 0, current_dialogue_id=next_dialogue_id)

            # Если это признание Лёвушки - отправляем фото
            if char_id == 1 and next_dialogue_id == "lev_secret":
                try:
                    with open("images/leva.jpg", "rb") as photo:
                        await update.message.reply_photo(photo=photo)
                except FileNotFoundError:
                    pass

            # Если есть варианты ответов - продолжаем диалог
            if next_dialogue["options"]:
                await update.message.reply_text(
                    next_dialogue["text"],
                    reply_markup=dialogue_keyboard(next_dialogue["options"])
                )
                return CHATTING
            else:
                # Концовка - проверяем текст концовки
                if char_id == 1 and "ну блин эээ хз поплачь маме тогда" in next_dialogue["text"]:
                    try:
                        with open("images/leva.jpg", "rb") as photo:
                            await update.message.reply_photo(photo=photo)
                    except FileNotFoundError:
                        pass

                await update.message.reply_text(next_dialogue["text"])
                users_state.pop(user_id, None)
                return ConversationHandler.END
        else:
            # Если следующего диалога нет - завершаем
            ending_text = get_ending_with_twist(state["affection"], char_id, user_choice)

            # Проверяем текст концовки для отправки фото
            if char_id == 1 and "ну блин эээ хз поплачь маме тогда" in ending_text:
                try:
                    with open("images/leva.jpg", "rb") as photo:
                        await update.message.reply_photo(photo=photo)
                except FileNotFoundError:
                    pass

            await update.message.reply_text(ending_text)
            users_state.pop(user_id, None)
            return ConversationHandler.END
    else:
        await update.message.reply_text("Выбери один из вариантов кнопок")
        return CHATTING

def get_ending_with_twist(affection: int, char_id: int, last_choice: str) -> str:
    if char_id == 0:  # Финн
        if affection >= 10:
            return "💗 Финн: 'Твой интеллект меня покорил! Давай построим финансовую империю вместе!' ❤️"
        elif affection >= 7:
            return "🙂 Финн: 'Было приятно пообщаться с умным человеком. Может, как-нибудь повторим?'"
        else:
            return "😅 Финн: 'Кажется, мы не на одной волне. Удачи в поисках!'"

    else:  # Лёвушка с сюжетным поворотом
        if "Ты все равно нравишься мне!" in last_choice and affection >= 8:
            return "💕 Лёвушка: 'го тимфортрес тогда че ты 💖'"
        elif affection >= 6:
            return "😊 Лёвушка: 'всё тихо АТО мешаешь мультики смотреть'"
        else:
            return "😢 Лёвушка: 'ну блин эээ хз поплачь маме тогда. я парень кста аахахахаа затролен'"


# === Команда для просмотра прогресса ===
async def progress(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id

    text = "📊 Твой прогресс:\n\n"

    for char in characters:
        char_id = char["id"]
        progress = db.get_user_progress(user_id, char_id)

        status = "✅ Завершено" if progress[3] else "📖 В процессе"
        text += f"{char['name']}: {progress[0]} очков, {status}\n"

    await update.message.reply_text(text)


# === Команда для сброса прогресса ===
async def reset_progress(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id

    # Создаем клавиатуру для выбора персонажа для сброса
    keyboard = []
    for char in characters:
        progress = db.get_user_progress(user_id, char["id"])
        if progress[3]:  # Если завершено
            keyboard.append([f"🔄 {char['name']}"])

    if not keyboard:
        await update.message.reply_text("У тебя нет завершенных персонажей для перепрохождения!")
        return

    keyboard.append(["❌ Отмена"])

    await update.message.reply_text(
        "Выбери персонажа, историю которого хочешь перепройти:",
        reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)
    )
    return "RESET_CHOICE"


# === Обработка выбора сброса ===
async def handle_reset_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    choice = update.message.text

    if choice == "❌ Отмена":
        await update.message.reply_text("Сброс отменен.")
        return ConversationHandler.END

    # Ищем персонажа по имени (убираем эмодзи)
    char_name = choice[2:]  # Убираем "🔄 "
    for char in characters:
        if char["name"] == char_name:
            # Сбрасываем прогресс
            db.conn.execute('''
                DELETE FROM user_progress 
                WHERE user_id = ? AND character_id = ?
            ''', (user_id, char["id"]))
            db.conn.commit()

            await update.message.reply_text(
                f"✅ Прогресс с {char['name']} сброшен! Можешь начать заново с /start",
                reply_markup=ReplyKeyboardMarkup([[]], resize_keyboard=True)
            )
            return ConversationHandler.END

    await update.message.reply_text("Персонаж не найден.")
    return ConversationHandler.END

# === Отмена ===
async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    users_state.pop(user_id, None)
    await update.message.reply_text(
        "Сессия завершена. Чтобы начать заново, напиши /start",
        reply_markup=ReplyKeyboardMarkup([[]], resize_keyboard=True)
    )
    return ConversationHandler.END


# === Основная функция ===
# === Команда для сброса прогресса ===
async def reset_progress(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id

    # Создаем клавиатуру для выбора персонажа для сброса
    keyboard = []
    for char in characters:
        progress = db.get_user_progress(user_id, char["id"])
        if progress[3]:  # Если завершено
            keyboard.append([f"🔄 {char['name']}"])

    if not keyboard:
        await update.message.reply_text("У тебя нет завершенных персонажей для перепрохождения!")
        return ConversationHandler.END

    keyboard.append(["❌ Отмена"])

    await update.message.reply_text(
        "Выбери персонажа, историю которого хочешь перепройти:",
        reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)
    )
    return "RESET_CHOICE"


# === Обработка выбора сброса ===
async def handle_reset_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    choice = update.message.text

    if choice == "❌ Отмена":
        await update.message.reply_text("Сброс отменен.")
        return ConversationHandler.END

    # Ищем персонажа по имени (убираем эмодзи)
    char_name = choice[2:]  # Убираем "🔄 "
    for char in characters:
        if char["name"] == char_name:
            # Сбрасываем прогресс
            db.conn.execute('''
                DELETE FROM user_progress 
                WHERE user_id = ? AND character_id = ?
            ''', (user_id, char["id"]))
            db.conn.commit()

            await update.message.reply_text(
                f"✅ Прогресс с {char['name']} сброшен! Можешь начать заново с /start",
                reply_markup=ReplyKeyboardMarkup([[]], resize_keyboard=True)
            )
            return ConversationHandler.END

    await update.message.reply_text("Персонаж не найден.")
    return ConversationHandler.END


# === Обновленная основная функция ===
def main():
    app = ApplicationBuilder().token(TOKEN).build()

    # ConversationHandler для сброса прогресса
    reset_conv_handler = ConversationHandler(
        entry_points=[CommandHandler('reset', reset_progress)],
        states={
            "RESET_CHOICE": [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_reset_choice)]
        },
        fallbacks=[CommandHandler('cancel', cancel)]
    )

    # Основной ConversationHandler
    main_conv_handler = ConversationHandler(
        entry_points=[CommandHandler('start', start)],
        states={
            CHOOSING_CHARACTER: [MessageHandler(filters.TEXT & ~filters.COMMAND, choose_character)],
            CHATTING: [MessageHandler(filters.TEXT & ~filters.COMMAND, chat)]
        },
        fallbacks=[CommandHandler('cancel', cancel)]
    )

    app.add_handler(main_conv_handler)
    app.add_handler(reset_conv_handler)  # Добавляем отдельный обработчик для reset
    app.add_handler(CommandHandler('progress', progress))

    print("Бот запущен...")
    app.run_polling()


if __name__ == '__main__':
    main()