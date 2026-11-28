"""Язык текста, который ядро пишет в файлы и в ход операции (отчёты, единицы, оглавление, имена полей).

Интерфейс сообщает язык методом set_lang; по умолчанию — русский. t("…") возвращает перевод строки,
t("… {}", x) — с подстановкой (позиционные {} как в str.format).
"""
from __future__ import annotations

LANG = "ru"
_COL = {"en": 0, "pt": 1, "es": 2, "it": 3}

_T: dict[str, tuple[str, str, str, str]] = {
    # пакетная обработка
    "распознано страниц: {}": ("pages recognized: {}", "páginas reconhecidas: {}", "páginas reconocidas: {}", "pagine riconosciute: {}"),
    "скрыто фрагментов: {}": ("fragments redacted: {}", "fragmentos ocultados: {}", "fragmentos ocultados: {}", "frammenti oscurati: {}"),
    "ВНИМАНИЕ: проверка сокрытия нашла остатки: {}": ("WARNING: the redaction check found remains: {}", "ATENÇÃO: a verificação da ocultação encontrou restos: {}",
                                                     "ATENCIÓN: la comprobación de ocultación encontró restos: {}", "ATTENZIONE: la verifica dell'oscuramento ha trovato residui: {}"),
    "сжатие: {} → {} КБ": ("compression: {} → {} KB", "compressão: {} → {} KB", "compresión: {} → {} KB", "compressione: {} → {} KB"),
    "Обработка: {}": ("Processing: {}", "Processando: {}", "Procesando: {}", "Elaborazione: {}"),
    "Отчёт": ("Report", "Relatório", "Informe", "Report"),
    "отчёт_обработки": ("processing_report", "relatorio_processamento", "informe_procesamiento", "report_elaborazione"),
    "Файл": ("File", "Arquivo", "Archivo", "File"),
    "Результат": ("Result", "Resultado", "Resultado", "Risultato"),
    "Статус": ("Status", "Status", "Estado", "Stato"),
    "Страниц": ("Pages", "Páginas", "Páginas", "Pagine"),
    "Размер до, КБ": ("Size before, KB", "Tamanho antes, KB", "Tamaño antes, KB", "Dimensione prima, KB"),
    "Размер после, КБ": ("Size after, KB", "Tamanho depois, KB", "Tamaño después, KB", "Dimensione dopo, KB"),
    "Время, с": ("Time, s", "Tempo, s", "Tiempo, s", "Tempo, s"),
    "Примечания": ("Notes", "Observações", "Observaciones", "Note"),
    "готово": ("done", "concluído", "listo", "fatto"),
    "ошибка: {}": ("error: {}", "erro: {}", "error: {}", "errore: {}"),
    # сравнение
    "Сопоставление страниц": ("Matching pages", "Pareando páginas", "Emparejando páginas", "Abbinamento pagine"),
    "Сравнение страниц": ("Comparing pages", "Comparando páginas", "Comparando páginas", "Confronto pagine"),
    "Версия 1": ("Version 1", "Versão 1", "Versión 1", "Versione 1"),
    "Версия 2": ("Version 2", "Versão 2", "Versión 2", "Versione 2"),
    "Сравнение документов": ("Document comparison", "Comparação de documentos", "Comparación de documentos", "Confronto documenti"),
    "Было: {} ({} стр.)": ("Before: {} ({} pp.)", "Antes: {} ({} pág.)", "Antes: {} ({} pág.)", "Prima: {} ({} pag.)"),
    "Стало: {} ({} стр.)": ("After: {} ({} pp.)", "Depois: {} ({} pág.)", "Después: {} ({} pág.)", "Dopo: {} ({} pag.)"),
    "Страниц без изменений: {}": ("Unchanged pages: {}", "Páginas sem alterações: {}", "Páginas sin cambios: {}", "Pagine invariate: {}"),
    "Изменено страниц: {}": ("Changed pages: {}", "Páginas alteradas: {}", "Páginas modificadas: {}", "Pagine modificate: {}"),
    "Добавлено страниц: {}": ("Added pages: {}", "Páginas adicionadas: {}", "Páginas añadidas: {}", "Pagine aggiunte: {}"),
    "Удалено страниц: {}": ("Deleted pages: {}", "Páginas excluídas: {}", "Páginas eliminadas: {}", "Pagine eliminate: {}"),
    "Изменений текста: {}": ("Text changes: {}", "Alterações de texto: {}", "Cambios de texto: {}", "Modifiche al testo: {}"),
    "Изменений изображения: {}": ("Image changes: {}", "Alterações de imagem: {}", "Cambios de imagen: {}", "Modifiche all'immagine: {}"),
    "Красным — удалённый или заменённый текст, зелёным — новый, оранжевым — изменения изображения.": (
        "Red — deleted or replaced text, green — new text, orange — image changes.",
        "Vermelho — texto excluído ou substituído, verde — novo, laranja — alterações de imagem.",
        "Rojo: texto eliminado o sustituido; verde: nuevo; naranja: cambios de imagen.",
        "Rosso — testo eliminato o sostituito, verde — nuovo, arancione — modifiche all'immagine."),
    "Стр. {}  →  стр. {}: ": ("Page {}  →  page {}: ", "Pág. {}  →  pág. {}: ", "Pág. {}  →  pág. {}: ", "Pag. {}  →  pag. {}: "),
    "страница добавлена": ("page added", "página adicionada", "página añadida", "pagina aggiunta"),
    "страница удалена": ("page deleted", "página excluída", "página eliminada", "pagina eliminata"),
    "без изменений": ("unchanged", "sem alterações", "sin cambios", "invariata"),
    "изменений {}": ("changes: {}", "alterações: {}", "cambios: {}", "modifiche: {}"),
    "нет страницы": ("no page", "sem página", "sin página", "nessuna pagina"),
    # измерения, штампы, очистка
    "м": ("m", "m", "m", "m"), "мм": ("mm", "mm", "mm", "mm"), "м²": ("m²", "m²", "m²", "m²"), "см²": ("cm²", "cm²", "cm²", "cm²"),
    "Штамп": ("Stamp", "Carimbo", "Sello", "Timbro"),
    "Измерение": ("Measurement", "Medição", "Medición", "Misura"),
    "Очистка сканов": ("Scan cleanup", "Limpeza de digitalizações", "Limpieza de escaneos", "Pulizia scansioni"),
    # поля формы
    "Поле": ("Field", "Campo", "Campo", "Campo"),
    "Флажок": ("Checkbox", "Caixa", "Casilla", "Casella"),
    "Дата": ("Date", "Data", "Fecha", "Data"),
    "Подпись": ("Signature", "Assinatura", "Firma", "Firma"),
    "Список": ("List", "Lista", "Lista", "Elenco"),
    # сборка документа
    "Преобразование {} через LibreOffice…": ("Converting {} with LibreOffice…", "Convertendo {} com o LibreOffice…",
                                             "Convirtiendo {} con LibreOffice…", "Conversione di {} con LibreOffice…"),
    "Сбор страниц из файлов": ("Collecting pages from files", "Reunindo páginas dos arquivos", "Reuniendo páginas de los archivos", "Raccolta pagine dai file"),
    "Применение правок": ("Applying edits", "Aplicando edições", "Aplicando cambios", "Applicazione modifiche"),
    "Сборка страниц": ("Assembling pages", "Montando páginas", "Montando páginas", "Assemblaggio pagine"),
    "Содержание": ("Contents", "Sumário", "Índice", "Sommario"),
    "Изображения страниц": ("Page images", "Imagens das páginas", "Imágenes de páginas", "Immagini delle pagine"),
    "Листы чертежа": ("Drawing sheets", "Folhas do desenho", "Hojas del dibujo", "Fogli del disegno"),
    "Чтение чертежа DWG…": ("Reading the DWG drawing…", "Lendo o desenho DWG…", "Leyendo el dibujo DWG…", "Lettura del disegno DWG…"),
    "Разбор чертежа…": ("Parsing the drawing…", "Analisando o desenho…", "Analizando el dibujo…", "Analisi del disegno…"),
    "Лист «{}» ({} из {}): объекты": ("Sheet “{}” ({} of {}): objects", "Folha “{}” ({} de {}): objetos", "Hoja «{}» ({} de {}): objetos", "Foglio «{}» ({} di {}): oggetti"),
    "Лист «{}» ({} из {}): запись страницы": ("Sheet “{}” ({} of {}): writing the page", "Folha “{}” ({} de {}): gravando a página", "Hoja «{}» ({} de {}): escribiendo la página", "Foglio «{}» ({} di {}): scrittura della pagina"),
    "Лист": ("Sheet", "Folha", "Hoja", "Foglio"),
    "Модель": ("Model", "Modelo", "Modelo", "Modello"),
    "Для DWG нужен бесплатный ODA File Converter.": ("DWG needs the free ODA File Converter.", "O DWG requer o ODA File Converter gratuito.",
                                                    "Para DWG se necesita el ODA File Converter gratuito.", "Per il DWG serve l'ODA File Converter gratuito."),
    "Этот DWG не читается встроенным модулем. Установите бесплатный ODA File Converter.": (
        "The built-in module can't read this DWG. Install the free ODA File Converter.",
        "O módulo interno não lê este DWG. Instale o ODA File Converter gratuito.",
        "El módulo integrado no puede leer este DWG. Instale el ODA File Converter gratuito.",
        "Il modulo integrato non legge questo DWG. Installa l'ODA File Converter gratuito."),
    "ODA File Converter не смог преобразовать файл: {}": ("ODA File Converter could not convert the file: {}",
        "O ODA File Converter não conseguiu converter o arquivo: {}", "ODA File Converter no pudo convertir el archivo: {}",
        "ODA File Converter non è riuscito a convertire il file: {}"),
    "Подготовка к печати": ("Preparing to print", "Preparando a impressão", "Preparando la impresión", "Preparazione della stampa"),
    "Не печатать": ("Do not print", "Não imprimir", "No imprimir", "Non stampare"),
    "страница": ("page", "pagina", "pagina", "pagina"),
}


def set_lang(lang: str = "ru") -> dict:
    """Язык ядра: ru, en, pt, es, it."""
    global LANG
    LANG = lang if lang == "ru" or lang in _COL else "ru"
    return {"lang": LANG}


def t(s: str, *args) -> str:
    out = s if LANG == "ru" else (_T.get(s) or (s,) * 4)[_COL[LANG]]
    return out.format(*args) if args else out
