let pdfDoc = null;
let currentPage = 1;
let documentId = null;
let translations = [];   // 每页自动翻译
let comments = [];       // 每页自动点评
let qaData = [];         // 每页问答历史（与后端同步）
let totalPages = 0;

const scrollContainer = document.getElementById('scroll-container');
const commentArea = document.getElementById('comment-area');
const commentContent = document.getElementById('comment-content');
const commentPageLabel = document.getElementById('comment-page-label');
const questionInput = document.getElementById('question-input');
const askBtn = document.getElementById('ask-btn');
const historySelect = document.getElementById('history-select');
const statusEl = document.getElementById('status');

pdfjsLib.GlobalWorkerOptions.workerSrc =
    'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js';

let asking = false;

/* ===================== 历史文件列表 ===================== */
async function refreshHistory(selectId) {
    try {
        const resp = await fetch('/documents');
        const data = await resp.json();
        const docs = data.documents || [];

        const current = selectId || historySelect.value;
        historySelect.innerHTML = '<option value="">— 选择已处理文件 —</option>';
        docs.forEach(d => {
            const opt = document.createElement('option');
            opt.value = d.document_id;
            const date = d.created_at
                ? new Date(d.created_at * 1000).toLocaleString()
                : '';
            opt.textContent = `${d.filename}（${d.total_pages}页）${date ? ' ' + date : ''}`;
            historySelect.appendChild(opt);
        });
        if (current) historySelect.value = current;
    } catch (e) {
        console.error('读取历史失败', e);
    }
}

/* ===================== 上传 ===================== */
document.getElementById('upload-btn').addEventListener('click', async () => {
    const fileInput = document.getElementById('pdf-file');
    if (!fileInput.files.length) {
        alert('请选择PDF文件');
        return;
    }

    const formData = new FormData();
    formData.append('file', fileInput.files[0]);

    statusEl.textContent = '上传处理中，请稍候...（首次处理需逐页翻译点评）';

    try {
        const resp = await fetch('/upload', { method: 'POST', body: formData });
        const data = await resp.json();
        if (data.error) throw new Error(data.error);

        statusEl.textContent = data.cached ? '已命中缓存，直接加载' : '处理完成';
        await loadDocument(data.document_id, data.file_url);
        await refreshHistory(data.document_id);
        fileInput.value = '';
    } catch (err) {
        statusEl.textContent = '错误: ' + err.message;
        alert('上传失败: ' + err.message);
    }
});

/* ===================== 打开/删除历史 ===================== */
document.getElementById('open-history-btn').addEventListener('click', async () => {
    const id = historySelect.value;
    if (!id) {
        alert('请先选择一个历史文件');
        return;
    }
    statusEl.textContent = '加载中...';
    try {
        await loadDocument(id, `/uploads/${id}.pdf`);
        statusEl.textContent = '加载完成';
    } catch (err) {
        statusEl.textContent = '错误: ' + err.message;
    }
});

document.getElementById('delete-history-btn').addEventListener('click', async () => {
    const id = historySelect.value;
    if (!id) {
        alert('请先选择一个历史文件');
        return;
    }
    if (!confirm('确定删除该文件的翻译、点评与问答记录吗？')) return;

    try {
        await fetch(`/document/${id}`, { method: 'DELETE' });
        if (id === documentId) {
            documentId = null;
            pdfDoc = null;
            document.getElementById('main-container').style.display = 'none';
            statusEl.textContent = '已删除';
        }
        await refreshHistory();
    } catch (e) {
        alert('删除失败: ' + e.message);
    }
});

/* ===================== 加载文档 ===================== */
async function loadDocument(docId, fileUrl) {
    const resp = await fetch(`/document/${docId}/data`);
    const doc = await resp.json();
    if (doc.error) throw new Error(doc.error);

    documentId = doc.document_id;
    totalPages = doc.total_pages;

    const pages = doc.pages || [];
    translations = pages.map(p => p.translation || '');
    comments = pages.map(p => p.comment || '');
    qaData = pages.map(p => p.qa || []);

    currentPage = 1;
    pdfDoc = await pdfjsLib.getDocument(fileUrl).promise;

    document.getElementById('main-container').style.display = 'flex';
    await renderAllPages();

    scrollContainer.scrollTop = 0;
    renderCommentArea(1);
}

/* ===================== 渲染 PDF 与翻译 ===================== */
async function renderAllPages() {
    scrollContainer.innerHTML = '';
    for (let pageNum = 1; pageNum <= totalPages; pageNum++) {
        const row = document.createElement('div');
        row.className = 'page-row';
        row.dataset.page = pageNum;

        const leftDiv = document.createElement('div');
        leftDiv.className = 'pdf-page';
        const canvas = document.createElement('canvas');
        leftDiv.appendChild(canvas);
        await renderPageToCanvas(pageNum, canvas);

        const rightDiv = document.createElement('div');
        rightDiv.className = 'translation';
        rightDiv.textContent = translations[pageNum - 1] || '(无翻译)';

        row.appendChild(leftDiv);
        row.appendChild(rightDiv);
        scrollContainer.appendChild(row);
    }
}

async function renderPageToCanvas(pageNum, canvas) {
    const page = await pdfDoc.getPage(pageNum);
    const baseViewport = page.getViewport({ scale: 1.0 });
    const scale = 600 / baseViewport.width;
    const viewport = page.getViewport({ scale });
    canvas.width = viewport.width;
    canvas.height = viewport.height;
    const context = canvas.getContext('2d');
    await page.render({ canvasContext: context, viewport }).promise;
}

/* ===================== 滚动 → 当前页 ===================== */
let scrollTimer = null;
scrollContainer.addEventListener('scroll', () => {
    if (scrollTimer) return;
    scrollTimer = setTimeout(() => {
        scrollTimer = null;
        updateActivePage();
    }, 100);
});

function updateActivePage() {
    const rows = scrollContainer.querySelectorAll('.page-row');
    if (!rows.length) return;

    const containerRect = scrollContainer.getBoundingClientRect();
    let minDist = Infinity;
    let activePage = 1;

    rows.forEach(row => {
        const rect = row.getBoundingClientRect();
        const dist = Math.abs(rect.top - containerRect.top);
        if (dist < minDist) {
            minDist = dist;
            activePage = parseInt(row.dataset.page, 10);
        }
    });

    if (activePage !== currentPage) {
        currentPage = activePage;
        renderCommentArea(currentPage);
    }
}

/* ===================== 点评 + 问答历史渲染 ===================== */
function renderCommentArea(page) {
    commentPageLabel.textContent = `第 ${page} 页 / 共 ${totalPages} 页`;
    commentContent.scrollTop = 0;
    commentContent.innerHTML = '';

    // 1) 自动点评
    const autoDiv = document.createElement('div');
    autoDiv.className = 'auto-comment';
    autoDiv.textContent = comments[page - 1] || '(无点评)';
    commentContent.appendChild(autoDiv);

    // 2) 问答记录
    const qaList = qaData[page - 1] || [];
    if (qaList.length) {
        const header = document.createElement('div');
        header.className = 'qa-header';
        header.textContent = '【问答记录】';
        commentContent.appendChild(header);

        qaList.forEach(item => {
            const itemDiv = document.createElement('div');
            itemDiv.className = 'qa-item';

            const qDiv = document.createElement('div');
            qDiv.className = 'qa-q';
            qDiv.textContent = 'Q: ' + item.q;

            const aDiv = document.createElement('div');
            aDiv.className = 'qa-a';
            aDiv.textContent = 'A: ' + item.a;

            itemDiv.appendChild(qDiv);
            itemDiv.appendChild(aDiv);
            commentContent.appendChild(itemDiv);
        });
    }
}

/* ===================== 提问 ===================== */
function showThinking() {
    const existing = document.getElementById('thinking-indicator');
    if (existing) existing.remove();
    const div = document.createElement('div');
    div.className = 'qa-item thinking';
    div.id = 'thinking-indicator';
    div.textContent = '思考中...';
    commentContent.appendChild(div);
    commentContent.scrollTop = commentContent.scrollHeight;
}

async function askQuestion() {
    if (asking) return;
    const question = questionInput.value.trim();
    if (!question || !documentId) return;

    const page = currentPage;
    asking = true;
    askBtn.disabled = true;
    questionInput.value = '';
    showThinking();

    try {
        const resp = await fetch('/question', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                document_id: documentId,
                page: page,
                question: question
            })
        });
        const data = await resp.json();
        if (data.error) throw new Error(data.error);

        qaData[page - 1] = data.qa || [];
        renderCommentArea(page);
        // 滚到最新一条问答
        commentContent.scrollTop = commentContent.scrollHeight;
    } catch (err) {
        renderCommentArea(page);
        questionInput.value = question;
        alert('提问失败: ' + err.message);
    } finally {
        asking = false;
        askBtn.disabled = false;
        questionInput.focus();
    }
}

askBtn.addEventListener('click', askQuestion);
questionInput.addEventListener('keypress', e => {
    if (e.key === 'Enter') askQuestion();
});

/* ===================== 拖动调整点评区高度 ===================== */
(function initResizer() {
    const resizer = document.getElementById('comment-resizer');
    let resizing = false;
    let startY = 0;
    let startH = 0;

    resizer.addEventListener('mousedown', e => {
        resizing = true;
        startY = e.clientY;
        startH = commentArea.offsetHeight;
        document.body.style.userSelect = 'none';
        document.body.style.cursor = 'ns-resize';
        e.preventDefault();
    });

    document.addEventListener('mousemove', e => {
        if (!resizing) return;
        const dy = startY - e.clientY;
        let h = startH + dy;
        const maxH = window.innerHeight * 0.6;
        h = Math.max(80, Math.min(h, maxH));
        commentArea.style.height = h + 'px';
    });

    document.addEventListener('mouseup', () => {
        if (resizing) {
            resizing = false;
            document.body.style.userSelect = '';
            document.body.style.cursor = '';
        }
    });
})();

/* ===================== 初始化 ===================== */
refreshHistory();