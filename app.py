from flask import Flask, render_template, request, session, redirect, url_for
import json
import os
from gigachat import GigaChat
from gigachat.models import Chat, Messages, MessagesRole
import asyncio
from datetime import datetime

app = Flask(__name__)
app.secret_key = 'supersecretkey-change-in-production'


try:
    loop = asyncio.get_running_loop()
except RuntimeError:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

giga = GigaChat(credentials="MDE5ZDQyMDMtZDU5NC03OWM3LTliZjItZDZkM2EwMTQ2MmIzOjM4ZjFlNTAxLWQ5OWMtNDlkMS1iNDVmLWRiM2ExNzc2YmMzZA==",
                temperature=0.3,      # выше = креативнее (0-1)
                top_p=0.9,
                max_tokens=1000,
                verify_ssl_certs=False)

# Загружаем уроки из JSON
def load_lessons():
    with open('data/lessons.json', 'r', encoding='utf-8') as f:
        return json.load(f)['lessons']

lessons = load_lessons()


topics = [
    {"id": 1, "name": "Тема 1: Семья"},
    {"id": 2, "name": "Тема 2: Еда"},
    {"id": 3, "name": "Тема 3: Путешествия"},
    {"id": 4, "name": "Тема 4: Работа"},
    {"id": 5, "name": "Тема 5: Хобби"},
]


def find_lesson(lesson_id):
    for lesson in lessons:
        if lesson['id'] == lesson_id:
            return lesson
    return None


@app.route('/')
def index():
    return render_template('index.html')

# Список всех уроков
@app.route('/lessons')
def lesson_list():
    topic_id = request.args.get('topic_id', type=int)
    selected_topic = None
    if topic_id:
        selected_topic = next((t for t in topics if t['id'] == topic_id), None)
    return render_template('lesson_list.html', 
                           topics=topics, 
                           selected_topic=selected_topic)

@app.route('/topic/<int:topic_id>/description')
def topic_description(topic_id):
    topic = next((t for t in topics if t['id'] == topic_id), None)
    if not topic:
        return "Тема не найдена", 404
    return render_template('topic_description.html', topic=topic)

@app.route('/topic/<int:topic_id>/words')
def topic_words(topic_id):
    topic = next((t for t in topics if t['id'] == topic_id), None)
    if not topic:
        return "Тема не найдена", 404
    return render_template('topic_words.html', topic=topic)

@app.route('/topic/<int:topic_id>/tests')
def topic_tests(topic_id):
    topic = next((t for t in topics if t['id'] == topic_id), None)
    if not topic:
        return "Тема не найдена", 404
    return render_template('topic_tests.html', topic=topic)

@app.route('/lesson/<int:lesson_id>')
def lesson_detail(lesson_id):
    lesson = find_lesson(lesson_id)
    if not lesson:
        return "Урок не найден", 404
    return render_template('lesson_detail.html', lesson=lesson)

@app.route('/exercise/<int:lesson_id>/<int:word_id>', methods=['GET', 'POST'])
def exercise(lesson_id, word_id):
    lesson = find_lesson(lesson_id)
    if not lesson:
        return "Урок не найден", 404
    
    word_data = None
    for w in lesson['words']:
        if w['id'] == word_id:
            word_data = w
            break
    
    if not word_data:
        return "Слово не найдено", 404
    
    if 'learned_words' not in session:
        session['learned_words'] = []
    
    if request.method == 'POST':
        user_answer = request.form['answer'].strip().lower()
        correct = word_data['translation'].lower()
        
        if user_answer == correct:
            if word_id not in session['learned_words']:
                session['learned_words'].append(word_id)
                session.modified = True
            message = f"Правильно! «{word_data['word']}» — это {word_data['translation']}."
            # Находим следующее невыученное слово в этом уроке
            next_word = None
            for w in lesson['words']:
                if w['id'] not in session['learned_words']:
                    next_word = w
                    break
            if next_word:
                return render_template('exercise.html', 
                                       message=message, 
                                       lesson=lesson, 
                                       word=next_word,
                                       next_url=url_for('exercise', lesson_id=lesson_id, word_id=next_word['id']))
            else:
                return render_template('exercise.html',
                                       message=message + " Поздравляю! Вы выучили все слова этого урока!",
                                       lesson=lesson, 
                                       word=None,
                                       next_url=url_for('lesson_detail', lesson_id=lesson_id))
        else:
            message = f"Неправильно. {word_data['word']} переводится как «{word_data['translation']}»."
            # Повторяем это же слово
            return render_template('exercise.html', 
                                   message=message, 
                                   lesson=lesson, 
                                   word=word_data,
                                   next_url=url_for('exercise', lesson_id=lesson_id, word_id=word_id))
    
    return render_template('exercise.html',
                           message=None, 
                           lesson=lesson, 
                           word=word_data,
                           next_url=None)

@app.route('/reset')
def reset_progress():
    session['learned_words'] = []
    session.modified = True
    return redirect(url_for('lesson_list'))


@app.route('/clear_history', methods=['POST'])
def clear_history():
    session.pop('chat_history', None)
    session.pop('chat_errors', None)
    return redirect(url_for('chat'))

@app.route('/clear_errors', methods=['POST'])
def clear_errors():
    session.pop('chat_errors', None)
    return redirect(url_for('chat'))

import json
import re

@app.route('/chat', methods=['GET', 'POST'])
def chat():
    bot_response = None
    user_message = None
    errors_list = session.get('chat_errors', [])
    history = session.get('chat_history', [])

    if request.method == 'POST':
        user_message = request.form.get('message', '').strip()
        if user_message:
            # Добавляем сообщение пользователя в историю
            history.append({"role": "user", "content": user_message})

            system_prompt = (
                "Ты — автоматический репетитор английского, который **обязан** находить ВСЕ грамматические, орфографические и стилистические ошибки в КАЖДОМ сообщении пользователя. "
                "Даже если сообщение состоит из двух слов, ты должен проверить его на правильность.\n"
                "Твои ответы должны:\n"
                "1. Продолжать диалог естественно, отвечая на вопрос пользователя.\n"
                "2. Содержать блок 'errors' с описанием каждой найденной ошибки. Если ошибок нет, errors = [] (но старайся находить).\n"
                "3. Никогда не пропускать очевидные ошибки: отсутствие подлежащего, неправильное время, неправильный порядок слов, отсутствие апострофа, неправильный предлог и т.д.\n\n"
                "Формат ответа — строгий JSON:\n"
                "{\n"
                "  \"reply\": \"твой ответ пользователю (продолжение диалога)\",\n"
                "  \"errors\": [\n"
                "    {\n"
                "      \"original\": \"ошибочный фрагмент\",\n"
                "      \"correction\": \"исправленный вариант\",\n"
                "      \"explanation\": \"объяснение на русском\"\n"
                "    }\n"
                "  ]\n"
                "}\n\n"
                "Примеры:\n"
                "Пользователь: 'no, i wasnt'\n"
                "Ответ: {\"reply\": \"I see. Have you ever wanted to go?\", \"errors\": [{\"original\": \"i wasnt\", \"correction\": \"I haven't been\", \"explanation\": \"В ответе на вопрос 'Have you ever been...' нужно использовать Present Perfect: 'I haven't been'. Также 'I' всегда с большой буквы, а 'wasnt' пишется с апострофом: 'wasn't'.\"}]}\n"
                "Пользователь: 'me from Russia'\n"
                "Ответ: {\"reply\": \"Nice! What part of Russia are you from?\", \"errors\": [{\"original\": \"me from Russia\", \"correction\": \"I'm from Russia\", \"explanation\": \"В английском предложении обязательно нужно подлежащее и глагол. Правильно: 'I am from Russia' или 'I\\'m from Russia'.\"}]}\n"
                "Пользователь: 'yesterday i go to park'\n"
                "Ответ: {\"reply\": \"Did you enjoy it? What did you do there?\", \"errors\": [{\"original\": \"i go\", \"correction\": \"I went\", \"explanation\": \"Для действия в прошлом (yesterday) нужно использовать Past Simple: 'went' вместо 'go'.\"}]}\n"
                "Пользователь: 'She don't like coffee'\n"
                "Ответ: {\"reply\": \"Oh, many people prefer tea. What does she like?\", \"errors\": [{\"original\": \"She don't like\", \"correction\": \"She doesn't like\", \"explanation\": \"Для третьего лица единственного числа (she) используется 'doesn't' вместо 'don't'.\"}]}\n\n"
                "Теперь анализируй каждое сообщение пользователя и давай ответ в JSON."
            )


            messages_list = [Messages(role=MessagesRole.SYSTEM, content=system_prompt)]

            # Добавляем всю историю (кроме последнего сообщения, оно уже добавлено в history)
            for msg in history:
                if msg['role'] == 'user':
                    role = MessagesRole.USER
                else:
                    role = MessagesRole.ASSISTANT
                messages_list.append(Messages(role=role, content=msg['content']))

            if len(messages_list) > 12:
                messages_list = [messages_list[0]] + messages_list[-12:]

            payload = Chat(messages=messages_list)

            try:
                response = giga.chat(payload)
                raw_content = response.choices[0].message.content
                print(f"\n📨 [DEBUG] Сырой ответ от GigaChat:\n{raw_content}")

                # Очистка от маркеров JSON
                raw_content = re.sub(r'^```json\s*', '', raw_content)
                raw_content = re.sub(r'\s*```$', '', raw_content)
                data = json.loads(raw_content)

                bot_response = data.get("reply", "Извините, не удалось получить ответ.")
                new_errors = data.get("errors", [])

                # Добавляем новые ошибки в список (сверху)
                if new_errors:
                    for err in new_errors:
                        err["timestamp"] = datetime.now().strftime("%H:%M:%S")
                    errors_list = new_errors + errors_list
                    if len(errors_list) > 20:
                        errors_list = errors_list[:20]
                    session['chat_errors'] = errors_list

            except json.JSONDecodeError as e:
                bot_response = raw_content
                session['chat_errors'] = [{
                    "original": "Бот вернул некорректный формат",
                    "correction": "",
                    "explanation": str(e),
                    "timestamp": datetime.now().strftime("%H:%M:%S")
                }] + errors_list
            except Exception as e:
                bot_response = f"Ошибка при обращении к GigaChat: {e}"

            if bot_response:
                history.append({"role": "assistant", "content": bot_response})
                # Снова ограничим историю
                if len(history) > 20:
                    history = history[-20:]
                session['chat_history'] = history

    # GET-запрос: просто показываем страницу, но историю не очищаем
    return render_template('chat.html',
                           user_message=user_message,
                           bot_response=bot_response,
                           errors=session.get('chat_errors', []),
                           history=session.get('chat_history', []))


if __name__ == '__main__':
    app.run(debug=True)