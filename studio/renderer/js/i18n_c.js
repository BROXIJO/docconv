// Переводы шаблонов: {} в русской строке — подстановка; {1}, {2}… в переводе — её номер.
export default `
{} {} — сканы без текста.|{1} {2} — scans without text.|{1} {2} — digitalizações sem texto.|{1} {2}: escaneos sin texto.|{1} {2} — scansioni senza testo.
{} {}: анализ геометрии и сборка файла|{1} {2}: analyzing geometry and building the file|{1} {2}: analisando a geometria e montando o arquivo|{1} {2}: analizando la geometría y generando el archivo|{1} {2}: analisi della geometria e creazione del file
{} {}: последний — {}|{1} {2}: last by {3}|{1} {2}: última de {3}|{1} {2}: la última de {3}|{1} {2}: l'ultima di {3}
{} · {} · действует до {}{}|{1} · {2} · valid until {3}{4}|{1} · {2} · válido até {3}{4}|{1} · {2} · válido hasta {3}{4}|{1} · {2} · valido fino al {3}{4}
{} Б|{1} B|{1} B|{1} B|{1} B
{} КБ|{1} KB|{1} KB|{1} KB|{1} KB
{} МБ|{1} MB|{1} MB|{1} MB|{1} MB
{} из {}|{1} of {2}|{1} de {2}|{1} de {2}|{1} di {2}
{} м|{1} m|{1} m|{1} m|{1} m
{} м²|{1} m²|{1} m²|{1} m²|{1} m²
{} мм|{1} mm|{1} mm|{1} mm|{1} mm
{} пт|{1} pt|{1} pt|{1} pt|{1} pt
{} с|{1} s|{1} s|{1} s|{1} s
{} см²|{1} cm²|{1} cm²|{1} cm²|{1} cm²
{} стр.|{1} pp.|{1} pág.|{1} pág.|{1} pag.
{} файлов|{1} files|{1} arquivos|{1} archivos|{1} file
«{}» открыт как страницы (преобразован в PDF). Сохранение — в новый PDF.|“{1}” opened as pages (converted to PDF). It will be saved as a new PDF.|“{1}” aberto como páginas (convertido em PDF). Será salvo em um novo PDF.|«{1}» se abrió como páginas (convertido a PDF). Se guardará en un PDF nuevo.|«{1}» aperto come pagine (convertito in PDF). Verrà salvato in un nuovo PDF.
«{}» — старая версия (по умолчанию — новая)|“{1}” is the old version (new by default)|“{1}” é a versão antiga (por padrão, a nova)|«{1}» es la versión antigua (por defecto, la nueva)|«{1}» è la versione vecchia (predefinita: la nuova)
Автосохранение: {} {}|Autosave: {1} {2}|Salvamento automático: {1} {2}|Autoguardado: {1} {2}|Salvataggio automatico: {1} {2}
Было: «{}»|Was: “{1}”|Antes: “{1}”|Antes: «{1}»|Prima: «{1}»
В документе {} {} формы — заполняйте прямо на странице. Значения сохранятся в PDF.|The document has {1} form {2} — fill them right on the page. Values are saved in the PDF.|O documento tem {1} {2} de formulário — preencha direto na página. Os valores serão salvos no PDF.|El documento tiene {1} {2} de formulario: rellénelos en la página. Los valores se guardarán en el PDF.|Il documento ha {1} {2} modulo — compilali direttamente sulla pagina. I valori verranno salvati nel PDF.
Вкладка «{}»|Tab “{1}”|Aba “{1}”|Pestaña «{1}»|Scheda «{1}»
Внимание: проверка сокрытия нашла остатки ({}|Warning: the redaction check found remains ({1}|Atenção: a verificação da ocultação encontrou restos ({1}|Atención: la comprobación de ocultación encontró restos ({1}|Attenzione: la verifica dell'oscuramento ha trovato residui ({1}
Восстановлено: {}|Recovered: {1}|Recuperado: {1}|Recuperado: {1}|Recuperato: {1}
Все страницы ({})|All pages ({1})|Todas as páginas ({1})|Todas las páginas ({1})|Tutte le pagine ({1})
Вставить после ({} стр.)|Paste after ({1} pp.)|Colar depois ({1} pág.)|Pegar después ({1} pág.)|Incolla dopo ({1} pag.)
Вставка: {} {}|Paste: {1} {2}|Colar: {1} {2}|Pegar: {1} {2}|Incolla: {1} {2}
Выделенные страницы ({})|Selected pages ({1})|Páginas selecionadas ({1})|Páginas seleccionadas ({1})|Pagine selezionate ({1})
Выделено {} {} на {} {}|Highlighted {1} {2} on {3} {4}|Destacadas {1} {2} em {3} {4}|Resaltadas {1} {2} en {3} {4}|Evidenziate {1} {2} su {3} {4}
Выделено найденное: {}|Results highlighted: {1}|Resultados destacados: {1}|Resultados resaltados: {1}|Risultati evidenziati: {1}
Выделено страниц: {}|Pages selected: {1}|Páginas selecionadas: {1}|Páginas seleccionadas: {1}|Pagine selezionate: {1}
Готово за {} с: выпрямлено {}, убрано точек пыли: {}.|Done in {1} s: deskewed {2}, dust specks removed: {3}.|Concluído em {1} s: endireitadas {2}, manchas removidas: {3}.|Listo en {1} s: enderezadas {2}, motas eliminadas: {3}.|Fatto in {1} s: raddrizzate {2}, macchie rimosse: {3}.
Готово с ошибками: {} из {}|Finished with errors: {1} of {2}|Concluído com erros: {1} de {2}|Terminado con errores: {1} de {2}|Completato con errori: {1} di {2}
Готово: {} {}|Done: {1} {2}|Concluído: {1} {2}|Listo: {1} {2}|Fatto: {1} {2}
Готово: {} {} за {} с|Done: {1} {2} in {3} s|Concluído: {1} {2} em {3} s|Listo: {1} {2} en {3} s|Fatto: {1} {2} in {3} s
Готово: {} → {}{}|Done: {1} → {2}{3}|Concluído: {1} → {2}{3}|Listo: {1} → {2}{3}|Fatto: {1} → {2}{3}
Добавлено {} {} из {} {}|Added {1} {2} from {3} {4}|Adicionadas {1} {2} de {3} {4}|Añadidas {1} {2} de {3} {4}|Aggiunte {1} {2} da {3} {4}
Добавлено: {}|Added: {1}|Adicionado: {1}|Añadido: {1}|Aggiunto: {1}
Документ подписан: {}|Document signed: {1}|Documento assinado: {1}|Documento firmado: {1}|Documento firmato: {1}
Документ подписан: {}. Подписи целы.|Document signed: {1}. Signatures intact.|Documento assinado: {1}. Assinaturas íntegras.|Documento firmado: {1}. Firmas intactas.|Documento firmato: {1}. Firme integre.
Замена не удалась: {}|Replace failed: {1}|Falha na substituição: {1}|Error al reemplazar: {1}|Sostituzione non riuscita: {1}
Замена: {}|Replace: {1}|Substituição: {1}|Reemplazo: {1}|Sostituzione: {1}
Заменено: {} на {} {}|Replaced: {1} on {2} {3}|Substituído: {1} em {2} {3}|Reemplazado: {1} en {2} {3}|Sostituito: {1} su {2} {3}
Извлечено {} стр. в «{}»|Extracted {1} pp. to “{2}”|Extraídas {1} pág. para “{2}”|Extraídas {1} pág. en «{2}»|Estratte {1} pag. in «{2}»
Инструмент: {}|Tool: {1}|Ferramenta: {1}|Herramienta: {1}|Strumento: {1}
К сокрытию: {}|To redact: {1}|Para ocultar: {1}|Para ocultar: {1}|Da oscurare: {1}
Как соседняя ({}×{} мм)|Same as neighbor ({1}×{2} mm)|Igual à vizinha ({1}×{2} mm)|Como la contigua ({1}×{2} mm)|Come la vicina ({1}×{2} mm)
Комментарии ({})|Comments ({1})|Comentários ({1})|Comentarios ({1})|Commenti ({1})
Копирование {} стр. из «{}»|Copying {1} pp. from “{2}”|Copiando {1} pág. de “{2}”|Copiando {1} pág. de «{2}»|Copia di {1} pag. da «{2}»
Копия: {}|Copy: {1}|Cópia: {1}|Copia: {1}|Copia: {1}
Масштаб 1:{}|Scale 1:{1}|Escala 1:{1}|Escala 1:{1}|Scala 1:{1}
Масштаб листа 1:{}|Sheet scale 1:{1}|Escala da folha 1:{1}|Escala de la hoja 1:{1}|Scala del foglio 1:{1}
Масштаб по ширине: {} %|Fit width: {1} %|Ajustar à largura: {1} %|Ajustar al ancho: {1} %|Adatta alla larghezza: {1} %
Масштаб по штампу: {}{}|Scale from title block: {1}{2}|Escala pelo carimbo: {1}{2}|Escala por el cajetín: {1}{2}|Scala dal cartiglio: {1}{2}
Микрофон недоступен: {}|Microphone unavailable: {1}|Microfone indisponível: {1}|Micrófono no disponible: {1}|Microfono non disponibile: {1}
Найдено {} {}. Проверьте их: лишние удалите (Delete), тип и имя — на панели справа.|Found {1} {2}. Check them: delete extra ones (Delete); type and name are in the panel on the right.|Encontrados {1} {2}. Verifique: exclua os extras (Delete); tipo e nome ficam no painel à direita.|Encontrados {1} {2}. Revíselos: elimine los sobrantes (Supr); tipo y nombre en el panel derecho.|Trovati {1} {2}. Controllali: elimina quelli in più (Canc); tipo e nome sono nel pannello a destra.
Найдено полей: {}|Fields found: {1}|Campos encontrados: {1}|Campos encontrados: {1}|Campi trovati: {1}
Не сохранены: {}|Not saved: {1}|Não salvos: {1}|Sin guardar: {1}|Non salvati: {1}
Не удалось восстановить «{}»: {}|Could not recover “{1}”: {2}|Não foi possível recuperar “{1}”: {2}|No se pudo recuperar «{1}»: {2}|Impossibile recuperare «{1}»: {2}
Не удалось загрузить изображение: {}|Could not load the image: {1}|Não foi possível carregar a imagem: {1}|No se pudo cargar la imagen: {1}|Impossibile caricare l'immagine: {1}
Не удалось открыть «{}»: {}|Could not open “{1}”: {2}|Não foi possível abrir “{1}”: {2}|No se pudo abrir «{1}»: {2}|Impossibile aprire «{1}»: {2}
Не удалось подписать: {}|Could not sign: {1}|Não foi possível assinar: {1}|No se pudo firmar: {1}|Impossibile firmare: {1}
Не удалось разбить: {}|Could not split: {1}|Não foi possível dividir: {1}|No se pudo dividir: {1}|Impossibile dividere: {1}
Не удалось распознать: {}|Recognition failed: {1}|Falha no reconhecimento: {1}|Error de reconocimiento: {1}|Riconoscimento non riuscito: {1}
Не удалось сжать: {}|Could not compress: {1}|Não foi possível comprimir: {1}|No se pudo comprimir: {1}|Impossibile comprimere: {1}
Не удалось создать сертификат: {}|Could not create the certificate: {1}|Não foi possível criar o certificado: {1}|No se pudo crear el certificado: {1}|Impossibile creare il certificato: {1}
Не удалось сохранить отчёт: {}|Could not save the report: {1}|Não foi possível salvar o relatório: {1}|No se pudo guardar el informe: {1}|Impossibile salvare il report: {1}
Не удалось сохранить: {}|Could not save: {1}|Não foi possível salvar: {1}|No se pudo guardar: {1}|Impossibile salvare: {1}
Не удалось сравнить: {}|Could not compare: {1}|Não foi possível comparar: {1}|No se pudo comparar: {1}|Impossibile confrontare: {1}
Не удалось: {}|Failed: {1}|Falhou: {1}|Error: {1}|Non riuscito: {1}
Объединение: +{} {}|Merge: +{1} {2}|Mesclagem: +{1} {2}|Combinación: +{1} {2}|Unione: +{1} {2}
Ответить как «{}»…|Reply as “{1}”…|Responder como “{1}”…|Responder como «{1}»…|Rispondi come «{1}»…
Отличий: {}|Differences: {1}|Diferenças: {1}|Diferencias: {1}|Differenze: {1}
Отменено: {}|Undone: {1}|Desfeito: {1}|Deshecho: {1}|Annullato: {1}
Отпустите страницы в нужном месте документа «{}»|Drop the pages where you want them in “{1}”|Solte as páginas no lugar desejado de “{1}”|Suelte las páginas en el lugar deseado de «{1}»|Rilascia le pagine nel punto desiderato di «{1}»
Отчёт сохранён: {} стр.|Report saved: {1} pp.|Relatório salvo: {1} pág.|Informe guardado: {1} pág.|Report salvato: {1} pag.
Отчёт: {} · {} с|Report: {1} · {2} s|Relatório: {1} · {2} s|Informe: {1} · {2} s|Report: {1} · {2} s
Очистка сканов: {} стр.|Scan cleanup: {1} pp.|Limpeza de digitalizações: {1} pág.|Limpieza de escaneos: {1} pág.|Pulizia scansioni: {1} pag.
Ошибка: {}|Error: {1}|Erro: {1}|Error: {1}|Errore: {1}
Перемещение {} страниц|Move {1} pages|Mover {1} páginas|Mover {1} páginas|Sposta {1} pagine
Перемещение: {}|Move: {1}|Mover: {1}|Mover: {1}|Sposta: {1}
Повторено: {}|Redone: {1}|Refeito: {1}|Rehecho: {1}|Ripetuto: {1}
Подпись встанет в поле формы «{}».|The signature will go into form field “{1}”.|A assinatura ficará no campo “{1}”.|La firma irá en el campo «{1}».|La firma andrà nel campo «{1}».
Поле «{}» заполнено|Field “{1}” filled|Campo “{1}” preenchido|Campo «{1}» rellenado|Campo «{1}» compilato
Пометить к сокрытию {} {}? Проверьте пометки на страницах: при сохранении всё под ними будет удалено из файла безвозвратно.|Mark {1} {2} for redaction? Check the marks on the pages: on save everything under them is permanently removed from the file.|Marcar {1} {2} para ocultar? Verifique as marcas nas páginas: ao salvar, tudo sob elas será removido permanentemente.|¿Marcar {1} {2} para ocultar? Revise las marcas en las páginas: al guardar, todo lo que haya debajo se eliminará definitivamente.|Segnare {1} {2} da oscurare? Controlla i segni sulle pagine: al salvataggio tutto ciò che sta sotto verrà rimosso definitivamente.
Помечено к сокрытию: {}|Marked for redaction: {1}|Marcado para ocultar: {1}|Marcado para ocultar: {1}|Segnato da oscurare: {1}
Помечено к сокрытию: {} {}. Текст, изображения и графика под ними будут удалены из файла безвозвратно — восстановить их из сохранённого файла будет нельзя.|Marked for redaction: {1} {2}. Text, images and graphics under them will be permanently removed — they can't be recovered from the saved file.|Marcado para ocultar: {1} {2}. Texto, imagens e gráficos sob elas serão removidos permanentemente — não será possível recuperá-los do arquivo salvo.|Marcado para ocultar: {1} {2}. El texto, las imágenes y los gráficos debajo se eliminarán definitivamente; no se podrán recuperar del archivo guardado.|Segnato da oscurare: {1} {2}. Testo, immagini e grafica sotto verranno rimossi definitivamente — non sarà possibile recuperarli dal file salvato.
Помечено к сокрытию: {} на {} {}. Сокрытие выполнится при сохранении.|Marked for redaction: {1} on {2} {3}. Redaction is applied on save.|Marcado para ocultar: {1} em {2} {3}. A ocultação é feita ao salvar.|Marcado para ocultar: {1} en {2} {3}. Se ocultará al guardar.|Segnato da oscurare: {1} su {2} {3}. L'oscuramento verrà applicato al salvataggio.
Пустые страницы: {}|Blank pages: {1}|Páginas em branco: {1}|Páginas en blanco: {1}|Pagine vuote: {1}
Раздел {}|Section {1}|Seção {1}|Sección {1}|Sezione {1}
Разделитель «{}»|Divider “{1}”|Divisória “{1}”|Separador «{1}»|Separatore «{1}»
Размер: {}|Resize: {1}|Tamanho: {1}|Tamaño: {1}|Dimensione: {1}
Распознан текст: {} стр.|Text recognized: {1} pp.|Texto reconhecido: {1} pág.|Texto reconocido: {1} pág.|Testo riconosciuto: {1} pag.
Распознано (скопировано): «{}»|Recognized (copied): “{1}”|Reconhecido (copiado): “{1}”|Reconocido (copiado): «{1}»|Riconosciuto (copiato): «{1}»
Распознано {} {}, {} слов за {} с. Текст ищется и выделяется; в сохранённом PDF — невидимый текстовый слой.|Recognized {1} {2}, {3} words in {4} s. The text is searchable and selectable; the saved PDF gets an invisible text layer.|Reconhecidas {1} {2}, {3} palavras em {4} s. O texto pode ser pesquisado e selecionado; o PDF salvo tem uma camada de texto invisível.|Reconocidas {1} {2}, {3} palabras en {4} s. El texto se puede buscar y seleccionar; el PDF guardado tiene una capa de texto invisible.|Riconosciute {1} {2}, {3} parole in {4} s. Il testo è ricercabile e selezionabile; il PDF salvato ha un livello di testo invisibile.
С учётом распознанного текста на {} {}.|Including recognized text on {1} {2}.|Incluindo texto reconhecido em {1} {2}.|Incluido el texto reconocido en {1} {2}.|Incluso il testo riconosciuto su {1} {2}.
Свойства: {}|Properties: {1}|Propriedades: {1}|Propiedades: {1}|Proprietà: {1}
Слои ({})|Layers ({1})|Camadas ({1})|Capas ({1})|Livelli ({1})
Слои: {}|Layers: {1}|Camadas: {1}|Capas: {1}|Livelli: {1}
Слой «{}» {}|Layer “{1}” {2}|Camada “{1}” {2}|Capa «{1}» {2}|Livello «{1}» {2}
Сохранено изображений: {}|Images saved: {1}|Imagens salvas: {1}|Imágenes guardadas: {1}|Immagini salvate: {1}
Сохранено. Сокрытие проверено: под {} {} в файле ничего не осталось (удалено знаков: {}).|Saved. Redaction verified: nothing remains under {1} {2} in the file (characters removed: {3}).|Salvo. Ocultação verificada: nada restou sob {1} {2} no arquivo (caracteres removidos: {3}).|Guardado. Ocultación verificada: no queda nada bajo {1} {2} en el archivo (caracteres eliminados: {3}).|Salvato. Oscuramento verificato: sotto {1} {2} non resta nulla nel file (caratteri rimossi: {3}).
Сохранено: {} {}, {} за {} с|Saved: {1} {2}, {3} in {4} s|Salvo: {1} {2}, {3} em {4} s|Guardado: {1} {2}, {3} en {4} s|Salvato: {1} {2}, {3} in {4} s
Сохранить изменения в «{}»?|Save changes to “{1}”?|Salvar alterações em “{1}”?|¿Guardar los cambios en «{1}»?|Salvare le modifiche in «{1}»?
Сравнение — {}.pdf|Comparison — {1}.pdf|Comparação — {1}.pdf|Comparación — {1}.pdf|Confronto — {1}.pdf
Страница {} · {}×{} мм|Page {1} · {2}×{3} mm|Página {1} · {2}×{3} mm|Página {1} · {2}×{3} mm|Pagina {1} · {2}×{3} mm
Страница {} из {}|Page {1} of {2}|Página {1} de {2}|Página {1} de {2}|Pagina {1} di {2}
Удаление {} страниц|Delete {1} pages|Excluir {1} páginas|Eliminar {1} páginas|Elimina {1} pagine
Удалено {} {}|Deleted {1} {2}|Excluídas {1} {2}|Eliminadas {1} {2}|Eliminate {1} {2}
Удалено: {}|Deleted: {1}|Excluído: {1}|Eliminado: {1}|Eliminato: {1}
Удалить страницы ({})|Delete pages ({1})|Excluir páginas ({1})|Eliminar páginas ({1})|Elimina pagine ({1})
Чтение вслух: стр. {}|Reading aloud: page {1}|Leitura em voz alta: pág. {1}|Lectura en voz alta: pág. {1}|Lettura ad alta voce: pag. {1}
Шрифт «{}» не установлен — будет использован {} с близкими метриками.|Font “{1}” is not installed — {2} with similar metrics will be used.|A fonte “{1}” não está instalada — será usada {2} com métricas próximas.|La fuente «{1}» no está instalada; se usará {2} con métricas similares.|Il font «{1}» non è installato — verrà usato {2} con metriche simili.
Штамп «{}»|Stamp “{1}”|Carimbo “{1}”|Sello «{1}»|Timbro «{1}»
Экспорт готов{}|Export finished{1}|Exportação concluída{1}|Exportación terminada{1}|Esportazione completata{1}
Экспорт не удался: {}|Export failed: {1}|Falha na exportação: {1}|Error de exportación: {1}|Esportazione non riuscita: {1}
было: {} · стало: {}|was: {1} · now: {2}|antes: {1} · agora: {2}|antes: {1} · ahora: {2}|prima: {1} · ora: {2}
выделено: {}|selected: {1}|selecionado: {1}|seleccionado: {1}|selezionato: {1}
стр. {}|p. {1}|pág. {1}|pág. {1}|pag. {1}
стр. {} из {}|p. {1} of {2}|pág. {1} de {2}|pág. {1} de {2}|pag. {1} di {2}
текст: {}, изображение: {} · {} с|text: {1}, image: {2} · {3} s|texto: {1}, imagem: {2} · {3} s|texto: {1}, imagen: {2} · {3} s|testo: {1}, immagine: {2} · {3} s
шагов отмены: {}/{}|undo steps: {1}/{2}|passos de desfazer: {1}/{2}|pasos de deshacer: {1}/{2}|passi di annullamento: {1}/{2}
`;
