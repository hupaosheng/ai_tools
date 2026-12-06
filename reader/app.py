import os
import json
import uuid
import time
import hashlib
from pathlib import Path

from flask import Flask, request, jsonify, render_template, send_from_directory
from werkzeug.utils import secure_filename
import requests
from PyPDF2 import PdfReader

BASE_DIR = Path(__file__).parent

# ---------- 读取 .env ----------
ENV_PATH = BASE_DIR / '.env'
if ENV_PATH.exists():
    for line in ENV_PATH.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, v = line.split('=', 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        os.environ.setdefault(k, v)

# ---------- 目录 ----------
UPLOAD_DIR = BASE_DIR / 'uploads'
DOCS_DIR = BASE_DIR / 'data' / 'docs'
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
DOCS_DIR.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
app.config['UPLOAD_FOLDER'] = str(UPLOAD_DIR)

DEEPSEEK_API_KEY = os.getenv('DEEPSEEK_API_KEY', '').strip()
DEEPSEEK_URL = 'https://api.deepseek.com/chat/completions'

if not DEEPSEEK_API_KEY or DEEPSEEK_API_KEY == '你的key':
    print('=' * 56)
    print('[错误] 未检测到有效的 DEEPSEEK_API_KEY')
    print('请编辑 .env 文件并填写真实 Key：')
    print('  文件位置:', ENV_PATH)
    print('  内容示例: DEEPSEEK_API_KEY=sk-xxxxxxxxxxxxxxxx')
    print('=' * 56)
    raise SystemExit(1)


# ---------- 存储工具 ----------
def doc_path(doc_id):
    return DOCS_DIR / f'{doc_id}.json'


def load_doc(doc_id):
    p = doc_path(doc_id)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding='utf-8'))
    except Exception:
        return None


def save_doc(doc):
    doc_path(doc['doc_id']).write_text(
        json.dumps(doc, ensure_ascii=False, indent=2),
        encoding='utf-8'
    )


def list_docs():
    items = []
    for p in DOCS_DIR.glob('*.json'):
        try:
            d = json.loads(p.read_text(encoding='utf-8'))
            items.append({
                'document_id': d.get('doc_id'),
                'filename': d.get('filename', ''),
                'total_pages': d.get('total_pages', 0),
                'created_at': d.get('created_at', 0)
            })
        except Exception:
            continue
    items.sort(key=lambda x: x['created_at'], reverse=True)
    return items


# ---------- DeepSeek 调用 ----------
def call_deepseek(messages, temperature=0.7):
    headers = {
        'Content-Type': 'application/json',
        'Authorization': f'Bearer {DEEPSEEK_API_KEY}'
    }
    payload = {
        'model': 'deepseek-chat',
        'messages': messages,
        'temperature': temperature
    }
    resp = requests.post(DEEPSEEK_URL, headers=headers, json=payload, timeout=120)
    resp.raise_for_status()
    return resp.json()['choices'][0]['message']['content']


def extract_pdf_text(pdf_path):
    reader = PdfReader(str(pdf_path))
    pages_text = []
    for page in reader.pages:
        text = page.extract_text() or ''
        pages_text.append(text.strip())
    return pages_text


# ---------- 路由 ----------
@app.route('/')
def index():
    return render_template('index.html')


@app.route('/upload', methods=['POST'])
def upload_pdf():
    if 'file' not in request.files:
        return jsonify({'error': '没有文件'}), 400
    file = request.files['file']
    if not file.filename:
        return jsonify({'error': '文件名为空'}), 400
    if not file.filename.lower().endswith('.pdf'):
        return jsonify({'error': '仅支持 PDF 文件'}), 400

    tmp_path = UPLOAD_DIR / f'_tmp_{uuid.uuid4().hex}.pdf'
    file.save(tmp_path)

    try:
        content = tmp_path.read_bytes()
        doc_id = hashlib.md5(content).hexdigest()[:16]
        pdf_path = UPLOAD_DIR / f'{doc_id}.pdf'

        existing = load_doc(doc_id)
        if existing is not None and pdf_path.exists():
            tmp_path.unlink(missing_ok=True)
            return jsonify({
                'document_id': doc_id,
                'total_pages': existing.get('total_pages', 0),
                'file_url': f'/uploads/{doc_id}.pdf',
                'cached': True
            })

        if pdf_path.exists():
            pdf_path.unlink()
        tmp_path.replace(pdf_path)
    except Exception as e:
        tmp_path.unlink(missing_ok=True)
        return jsonify({'error': f'文件保存失败: {e}'}), 500

    try:
        pages_text = extract_pdf_text(pdf_path)
    except Exception as e:
        return jsonify({'error': f'PDF解析失败: {e}'}), 500

    pages = []
    for i, text in enumerate(pages_text):
        if not text:
            pages.append({
                'text': '',
                'translation': '（本页无文本）',
                'comment': '（本页无文本，无法点评）',
                'qa': []
            })
            continue

        try:
            trans_prompt = f"请将以下英文内容翻译成中文，保持段落格式：\n\n{text}"
            translation = call_deepseek([{'role': 'user', 'content': trans_prompt}])
        except Exception as e:
            translation = f'翻译失败: {e}'

        try:
            comment_prompt = (
                f"请对以下内容进行简短点评（100字以内），"
                f"指出其核心观点或价值：\n\n{text}"
            )
            comment = call_deepseek([{'role': 'user', 'content': comment_prompt}])
        except Exception as e:
            comment = f'点评失败: {e}'

        pages.append({
            'text': text,
            'translation': translation,
            'comment': comment,
            'qa': []
        })

    doc = {
        'doc_id': doc_id,
        'filename': file.filename,
        'created_at': int(time.time()),
        'total_pages': len(pages),
        'pages': pages
    }
    save_doc(doc)

    return jsonify({
        'document_id': doc_id,
        'total_pages': len(pages),
        'file_url': f'/uploads/{doc_id}.pdf',
        'cached': False
    })


@app.route('/uploads/<filename>')
def uploaded_file(filename):
    return send_from_directory(str(UPLOAD_DIR), filename)


@app.route('/documents')
def get_documents():
    return jsonify({'documents': list_docs()})


@app.route('/document/<doc_id>/data')
def get_document_data(doc_id):
    doc = load_doc(doc_id)
    if doc is None:
        return jsonify({'error': '文档不存在'}), 404
    return jsonify({
        'document_id': doc['doc_id'],
        'filename': doc.get('filename', ''),
        'total_pages': doc.get('total_pages', 0),
        'created_at': doc.get('created_at', 0),
        'file_url': f'/uploads/{doc_id}.pdf',
        'pages': doc.get('pages', [])
    })


@app.route('/document/<doc_id>', methods=['DELETE'])
def delete_document(doc_id):
    p = doc_path(doc_id)
    pdf = UPLOAD_DIR / f'{doc_id}.pdf'
    found = False
    if p.exists():
        p.unlink()
        found = True
    if pdf.exists():
        pdf.unlink()
        found = True
    if not found:
        return jsonify({'error': '文档不存在'}), 404
    return jsonify({'ok': True})


@app.route('/question', methods=['POST'])
def ask_question():
    data = request.json or {}
    doc_id = data.get('document_id')
    page = int(data.get('page', 1))
    question = (data.get('question') or '').strip()

    if not question:
        return jsonify({'error': '问题不能为空'}), 400

    doc = load_doc(doc_id)
    if doc is None:
        return jsonify({'error': '文档不存在'}), 404

    pages = doc.setdefault('pages', [])
    if not (1 <= page <= len(pages)):
        return jsonify({'error': '页码超出范围'}), 400

    page_text = pages[page - 1].get('text', '')

    prompt = (
        f"用户正在阅读PDF《{doc.get('filename', '')}》第{page}页，内容如下：\n"
        f"{page_text}\n\n"
        f"用户提问：{question}\n"
        f"请结合本页内容回答，并给出你的点评。"
    )

    try:
        answer = call_deepseek([{'role': 'user', 'content': prompt}])
    except Exception as e:
        # 调用失败 → 不入库、不污染点评
        return jsonify({'error': f'调用API失败: {e}'}), 500

    qa_list = pages[page - 1].setdefault('qa', [])
    qa_list.append({
        'q': question,
        'a': answer,
        'time': int(time.time())
    })
    save_doc(doc)

    return jsonify({'answer': answer, 'qa': qa_list})


if __name__ == '__main__':
    app.run(debug=True, threaded=True)