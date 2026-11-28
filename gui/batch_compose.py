"""Preparar, revisar y aprobar un lote (Fase 6, paso 6b). Lo usa gui/batches_page.

Diseño (skill frontend-design, línea de gui/theme.py):
* Dos momentos, uno tras otro, en la misma hoja: "preparar" (plantilla o IA y
  qué hacer con cada correo) y "revisar" (una tabla con todas las filas y el
  correo completo de la fila elegida). Así se ve siempre qué se va a aprobar.
* Lo que se aprueba es exactamente lo marcado en la tabla. Las filas "para
  revisar" (avisos de los filtros) no se marcan solas: hay que abrirlas y
  confirmar "He revisado este correo".
* Aprobar es irreversible: pide confirmación, con el número de correos y qué
  se hará con ellos. La primera vez, antes, el aviso legal (LSSI/RGPD).
"""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QFrame, QHBoxLayout,
                               QHeaderView, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
                               QRadioButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from core import batch as bt
from core import permissions
from core.i18n import N_, t, tn
from core.i18n import t as tr
from core.table_rows import ROW_MESSAGES as DATA_MESSAGES
from core.table_rows import row_message
from gui.widgets import label

STATUS_TEXT = {"ready": N_("Listo"), "review": N_("Revisar"), "ai_pending": N_("Sin redactar"),
               "ai_failed": N_("La IA falló"), "error": N_("Error")}
NO_GMAIL = N_("Conecta tu cuenta de Gmail en Ajustes para preparar envíos por lotes: los "
              "borradores y los envíos se hacen con ella.")
SEND_OFF = N_("Para enviar, activa el envío en Ajustes. Con el modo \"solo borradores\", un lote "
              "solo puede crear borradores.")
HOLES = N_("Usa {{Columna}} para rellenar con cada fila, por ejemplo: {cols}. Una llave suelta "
           "se escribe doble: {{{{ o }}}}.")
NO_REQUEST = N_("Esta tabla no tiene columna de petición. Vuelve a importarla y asigna la "
                "columna \"Petición para la IA\".")
LSSI = N_("Antes de tu primer envío por lotes\n\n"
        "Si envías comunicaciones comerciales a personas que no te las han pedido, la ley "
        "(LSSI y RGPD en España) puede exigir su consentimiento previo y que les ofrezcas una "
        "forma de darse de baja.\n\nTú eres el responsable de cumplirla. Automato no lo "
        "comprueba.")
CONFIRM = N_("¿Aprobar {n}?\n\n{what}\n\nAutomato firma esta lista: nadie podrá cambiar estos "
           "correos después. Podrás pausar o cancelar lo que aún no haya salido.")


def _row_message(code: str) -> str:
    if code in bt.ROW_MESSAGES:
        return tr(bt.ROW_MESSAGES[code])
    if code in DATA_MESSAGES:
        return row_message(code)
    return t("No se puede usar.")


def _when(send_at: str | None) -> str:
    if not send_at:
        return t("Al aprobar")
    return datetime.fromisoformat(send_at).strftime("%d/%m/%Y %H:%M")


class ComposePanel(QFrame):
    prepare_requested = Signal(dict)
    draft_requested = Signal(object, object)          # lote, filas (None = pendientes)
    stop_requested = Signal()
    approve_requested = Signal(object, object, object)  # lote, incluidas, revisadas
    closed = Signal()

    def __init__(self, settings, ask=None, info=None):
        super().__init__()
        self.setObjectName("importsheet")
        self.settings = settings
        self._ask = ask or self._ask_dialog
        self._info = info or self._info_dialog
        self.edit_row = None             # lo conecta la app (controlador)
        self._gmail = False
        self._table = None
        self._mapping: dict = {}
        self._prepared: dict | None = None
        self._reviewed: set[int] = set()
        self._current: int | None = None
        self._editing = False
        self._busy = False   # la IA está redactando (no se deduce del texto traducido)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 14, 18, 16)
        v.setSpacing(8)
        self.title = label("", "h3")
        v.addWidget(self.title)
        self.gmail_note = label(tr(NO_GMAIL), "warnbox", wrap=True)
        v.addWidget(self.gmail_note)
        self.compose = QWidget()
        self._build_compose(QVBoxLayout(self.compose))
        v.addWidget(self.compose)
        self.review = QWidget()
        self._build_review(QVBoxLayout(self.review))
        v.addWidget(self.review)
        self.hide()

    # ------------------------------------------------------------ preparar
    def _build_compose(self, v: QVBoxLayout) -> None:
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(label(t("¿Quién escribe los correos?"), "key"))
        self.mode_tpl = QRadioButton(t("Yo, con una plantilla que se rellena con cada fila"))
        self.mode_ai = QRadioButton(t("La IA, un correo a medida para cada fila"))
        self.mode_group = QButtonGroup(self)
        for b in (self.mode_tpl, self.mode_ai):
            self.mode_group.addButton(b)
            v.addWidget(b)
        self.mode_tpl.setChecked(True)
        for b in (self.mode_tpl, self.mode_ai):   # después: aún no existen las cajas
            b.toggled.connect(self._sync_compose)

        self.tpl_box = QWidget()
        tv = QVBoxLayout(self.tpl_box)
        tv.setContentsMargins(0, 6, 0, 0)
        self.subject = QLineEdit()
        self.subject.setPlaceholderText(t("Asunto, por ejemplo: Tu pedido, {{{name}}}", name=t("Nombre")))
        self.subject.setAccessibleName(t("Asunto de la plantilla"))
        self.subject.setMaxLength(bt.MAX_TEMPLATE_SUBJECT)
        self.body = QPlainTextEdit()
        self.body.setPlaceholderText(t("Hola {{{name}}},\n\n…", name=t("Nombre")))
        self.body.setAccessibleName(t("Cuerpo de la plantilla"))
        self.body.setMinimumHeight(140)
        self.holes = label("", "note", wrap=True)
        for w in (self.subject, self.body, self.holes):
            tv.addWidget(w)
        v.addWidget(self.tpl_box)

        self.ai_box = QWidget()
        av = QVBoxLayout(self.ai_box)
        av.setContentsMargins(0, 6, 0, 0)
        self.no_request = label(tr(NO_REQUEST), "warnbox", wrap=True)
        av.addWidget(self.no_request)
        av.addWidget(label(t("La IA solo ve la petición de cada fila y las columnas que marques "
                             "aquí. Nunca ve las direcciones de correo."), "note", wrap=True))
        self.context_box = QWidget()
        self.context_lay = QVBoxLayout(self.context_box)
        self.context_lay.setContentsMargins(0, 0, 0, 0)
        av.addWidget(self.context_box)
        self.footer = QPlainTextEdit()
        self.footer.setPlaceholderText(t("Pie fijo (opcional): firma, aviso legal… Se añade al "
                                         "final de cada correo, sin pasar por la IA."))
        self.footer.setAccessibleName(t("Pie fijo"))
        self.footer.setMaximumHeight(80)
        av.addWidget(self.footer)
        self.ai_limit = label("", "note", wrap=True)
        av.addWidget(self.ai_limit)
        v.addWidget(self.ai_box)

        v.addSpacing(4)
        v.addWidget(label(t("¿Qué hago con cada correo?"), "key"))
        self.out_draft = QRadioButton(t("Crear un borrador en Gmail (tú lo envías desde Gmail)"))
        self.out_send = QRadioButton(t("Enviarlo a la hora de su fila (o al aprobar, si no tiene)"))
        self.out_group = QButtonGroup(self)
        for b in (self.out_draft, self.out_send):
            self.out_group.addButton(b)
            v.addWidget(b)
        self.out_draft.setChecked(True)
        self.send_off = label(tr(SEND_OFF), "note", wrap=True)
        v.addWidget(self.send_off)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_btn = QPushButton(t("Cancelar"))
        self.cancel_btn.setProperty("variant", "quiet")
        self.cancel_btn.clicked.connect(self.close_panel)
        self.prepare_btn = QPushButton(t("Preparar los correos"))
        self.prepare_btn.clicked.connect(self._prepare)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.prepare_btn)
        v.addLayout(row)

    def _policy(self) -> permissions.Policy:
        return permissions.load_policy(self.settings.data.policy_file)

    def start(self, meta: dict, table: dict, mapping: dict) -> None:
        self._table, self._mapping, self._prepared = table, dict(mapping), None
        self._name = meta["name"]
        self._reviewed.clear()
        self.title.setText(t("Preparar un envío con «{name}»", name=meta["name"]))
        headers = table["headers"]
        cols = ", ".join("{" + h + "}" for h in headers if h.strip())
        self.holes.setText(tr(HOLES, cols=cols or "{" + t("Nombre") + "}"))
        while self.context_lay.count():
            w = self.context_lay.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.context_checks: list[tuple[int, QCheckBox]] = []
        for i, h in enumerate(headers):
            if i in (mapping.get("email"), mapping.get("request")) or not h.strip():
                continue
            cb = QCheckBox(t("Darle a la IA la columna «{name}»", name=h))
            cb.setChecked(i == mapping.get("name"))
            self.context_lay.addWidget(cb)
            self.context_checks.append((i, cb))
        self.compose.show()
        self.review.hide()
        self.show()
        self._sync_compose()

    def set_gmail(self, connected: bool) -> None:
        self._gmail = connected
        self._sync_compose()

    def _sync_compose(self) -> None:
        ai = self.mode_ai.isChecked()
        self.tpl_box.setVisible(not ai)
        self.ai_box.setVisible(ai)
        has_request = "request" in self._mapping
        self.no_request.setVisible(ai and not has_request)
        try:
            pol = self._policy()
            can_send = pol.sending["mode"] != "draft" or pol.batches["send_in_draft_mode"]
            limit = pol.batches["ai_max_rows"]
        except Exception:  # noqa: BLE001 - política ilegible: lo más estricto
            can_send, limit = False, 0
        self.ai_limit.setText(t("La IA redacta como máximo {limit} filas por lote (se cambia en "
                               "Ajustes). Cada fila tarda unos segundos.", limit=limit))
        self.out_send.setEnabled(can_send)
        if not can_send:
            self.out_draft.setChecked(True)
        self.send_off.setVisible(not can_send)
        self.gmail_note.setVisible(not self._gmail)
        self.compose.setEnabled(self._gmail)
        self.prepare_btn.setEnabled(self._gmail and (not ai or has_request))

    def _prepare(self) -> None:
        params = {"table": self._table, "mapping": self._mapping, "name": self._name,
                  "output": "send" if self.out_send.isChecked() else "draft"}
        if self.mode_ai.isChecked():
            params.update(mode="ai", footer=self.footer.toPlainText(),
                          context_cols=[i for i, cb in self.context_checks if cb.isChecked()])
        else:
            params.update(mode="template", subject=self.subject.text(),
                          body=self.body.toPlainText())
            try:   # errores de la plantilla, al momento y sin ir al Supervisor
                bt.check_template(params["subject"], self._table["headers"])
                bt.check_template(params["body"], self._table["headers"])
                if not params["subject"].strip() or not params["body"].strip():
                    raise bt.TemplateError("empty_template")
            except bt.TemplateError as e:
                self._error(str(e))
                return
        self.prepare_btn.setEnabled(False)
        self.prepare_requested.emit(params)

    # ------------------------------------------------------------ revisar
    def _build_review(self, v: QVBoxLayout) -> None:
        v.setContentsMargins(0, 0, 0, 0)
        self.summary = label("", "count")
        v.addWidget(self.summary)
        ai_row = QHBoxLayout()
        self.draft_btn = QPushButton(t("Redactar con la IA"))
        self.draft_btn.clicked.connect(lambda: self._draft(None))
        self.retry_btn = QPushButton(t("Reintentar las que fallaron"))
        self.retry_btn.setProperty("variant", "quiet")
        self.retry_btn.clicked.connect(self._retry)
        self.stop_btn = QPushButton(t("Detener"))
        self.stop_btn.setProperty("variant", "quiet")
        self.stop_btn.clicked.connect(self.stop_requested.emit)
        self.progress = label("", "muted")
        for w in (self.draft_btn, self.retry_btn, self.stop_btn, self.progress):
            ai_row.addWidget(w)
        ai_row.addStretch(1)
        v.addLayout(ai_row)
        self.grid = QTableWidget(0, 6)
        self.grid.setHorizontalHeaderLabels(["", t("Fila"), t("Para"), t("Asunto"), t("Envío"), t("Estado")])
        self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.grid.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.grid.setSelectionMode(QAbstractItemView.SingleSelection)
        self.grid.verticalHeader().setVisible(False)
        hh = self.grid.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        self.grid.setMinimumHeight(220)
        self.grid.setAccessibleName(t("Correos del lote"))
        self.grid.itemSelectionChanged.connect(self._show_row)
        self.grid.itemChanged.connect(self._on_check)
        v.addWidget(self.grid)

        self.detail = QFrame()
        dv = QVBoxLayout(self.detail)
        dv.setContentsMargins(0, 4, 0, 0)
        self.d_head = label("", "h3")
        self.d_problem = label("", "warnbox", wrap=True)
        self.d_subject = QLineEdit()
        self.d_subject.setReadOnly(True)
        self.d_subject.setAccessibleName(t("Asunto del correo"))
        self.d_body = QPlainTextEdit()
        self.d_body.setReadOnly(True)
        self.d_body.setAccessibleName(t("Cuerpo del correo"))
        self.d_body.setMinimumHeight(150)
        self.d_reviewed = QCheckBox(t("He revisado este correo y quiero incluirlo"))
        self.d_reviewed.toggled.connect(self._on_reviewed)
        drow = QHBoxLayout()
        self.edit_btn = QPushButton(t("Editar"))
        self.edit_btn.setProperty("variant", "quiet")
        self.edit_btn.clicked.connect(self._toggle_edit)
        drow.addWidget(self.d_reviewed)
        drow.addStretch(1)
        drow.addWidget(self.edit_btn)
        for w in (self.d_head, self.d_problem, self.d_subject, self.d_body):
            dv.addWidget(w)
        dv.addLayout(drow)
        v.addWidget(self.detail)

        self.error = label("", "banner", wrap=True)
        self.error.hide()
        v.addWidget(self.error)
        arow = QHBoxLayout()
        self.back_btn = QPushButton(t("Volver a preparar"))
        self.back_btn.setProperty("variant", "quiet")
        self.back_btn.clicked.connect(self._back)
        self.approve_btn = QPushButton("")
        self.approve_btn.clicked.connect(self._approve)
        arow.addWidget(self.back_btn)
        arow.addStretch(1)
        arow.addWidget(self.approve_btn)
        v.addLayout(arow)

    def _error(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))
        if text and not self.review.isVisibleTo(self):
            self._info(text)

    def on_prepared(self, prepared: dict) -> None:
        self._prepared = prepared
        self._reviewed.clear()
        self._error("")
        self.compose.hide()
        self.review.show()
        self.progress.setText("")
        self._busy = False
        self._fill()
        if any(r["status"] == "ai_pending" for r in prepared["rows"]):
            self._draft(None)

    def _draft(self, rows) -> None:
        self.draft_btn.setEnabled(False)
        self.retry_btn.setEnabled(False)
        self.stop_btn.setVisible(True)
        self.approve_btn.setEnabled(False)
        self.progress.setText(t("La IA está redactando…"))
        self._busy = True
        self.draft_requested.emit(self._prepared, rows)

    def _retry(self) -> None:
        self._draft({r["row"] for r in self._prepared["rows"] if r["status"] == "ai_failed"})

    def on_progress(self, n: int, total: int) -> None:
        self.progress.setText(t("Redactando {n} de {total}…", n=n, total=total))
        self._busy = True
        self._fill()

    def on_drafted(self, done: dict) -> None:
        self.progress.setText(t("Redactados: {ready}. Fallidos: {failed}.", ready=done["ready"],
                                failed=done["failed"]))
        self._busy = False
        self._fill()

    def on_failed(self, text: str) -> None:
        self.prepare_btn.setEnabled(True)
        self._error(text)
        if self._prepared is not None:
            self._fill()

    def _fill(self) -> None:
        rows = self._prepared["rows"]
        self.grid.blockSignals(True)
        keep = self._current
        self.grid.setRowCount(len(rows))
        for i, r in enumerate(rows):
            check = QTableWidgetItem()
            usable = r["status"] in ("ready", "review")
            flags = Qt.ItemIsSelectable | Qt.ItemIsEnabled
            if usable:
                flags |= Qt.ItemIsUserCheckable
            check.setFlags(flags)
            prev = getattr(self, "_checked", {}).get(r["row"])
            on = usable and (prev if prev is not None else r["status"] == "ready")
            if r["status"] == "review" and r["row"] not in self._reviewed:
                on = False
            check.setCheckState(Qt.Checked if on else Qt.Unchecked)
            check.setData(Qt.UserRole, r["row"])
            self.grid.setItem(i, 0, check)
            args = r.get("args") or {}
            status = tr(STATUS_TEXT.get(r["status"], r["status"]))
            if r["status"] == "error":
                status = _row_message(r["errors"][0]) if r["errors"] else t("Error")
            values = [str(r["row"] + 2), args.get("to") or r.get("to") or "",
                      args.get("subject", ""), _when(r.get("send_at")), status]
            for c, val in enumerate(values, start=1):
                self.grid.setItem(i, c, QTableWidgetItem(val))
        self.grid.blockSignals(False)
        # Solo se recuerda lo elegido en filas utilizables: una fila que la IA
        # redacta después parte de su valor por defecto (marcada si está lista).
        self._checked = {self.grid.item(i, 0).data(Qt.UserRole):
                         self.grid.item(i, 0).checkState() == Qt.Checked
                         for i in range(self.grid.rowCount())
                         if self.grid.item(i, 0).flags() & Qt.ItemIsUserCheckable}
        self._summary()
        if keep is not None:
            self._select(keep)

    def _summary(self) -> None:
        rows = self._prepared["rows"]
        count = {k: sum(1 for r in rows if r["status"] == k) for k in STATUS_TEXT}
        parts = [t("{n} listos", n=count["ready"])]
        if count["review"]:
            parts.append(t("{n} para revisar", n=count["review"]))
        if count["ai_pending"] or count["ai_failed"]:
            parts.append(t("{n} sin redactar", n=count["ai_pending"] + count["ai_failed"]))
        if count["error"]:
            parts.append(t("{n} con errores", n=count["error"]))
        self.summary.setText(", ".join(parts))
        ai = any(r.get("source") == "ai" for r in rows)
        busy = self._busy
        self.draft_btn.setVisible(ai)
        self.draft_btn.setEnabled(ai and not busy and count["ai_pending"] > 0)
        self.retry_btn.setVisible(ai and count["ai_failed"] > 0)
        self.retry_btn.setEnabled(not busy)
        self.stop_btn.setVisible(busy)
        n = len(self.included())
        if self._prepared["operation"] == "gmail.send":
            text = tn("Aprobar y enviar 1 correo", "Aprobar y enviar {n} correos", n)
        else:
            text = tn("Aprobar y crear 1 correo", "Aprobar y crear {n} correos", n)
        self.approve_btn.setText(text)
        self.approve_btn.setEnabled(n > 0 and not busy)

    def included(self) -> set[int]:
        return {row for row, on in getattr(self, "_checked", {}).items() if on}

    def _entry(self, row: int) -> dict:
        return next(r for r in self._prepared["rows"] if r["row"] == row)

    def _on_check(self, item) -> None:
        if item.column() != 0:
            return
        row = item.data(Qt.UserRole)
        on = item.checkState() == Qt.Checked
        if on and self._entry(row)["status"] == "review" and row not in self._reviewed:
            # Una fila con avisos solo se incluye desde su detalle, tras leerla.
            self.grid.blockSignals(True)
            item.setCheckState(Qt.Unchecked)
            self.grid.blockSignals(False)
            self._select(row)
            self._error(t("Esta fila tiene avisos: léela y marca \"He revisado este correo\"."))
            return
        self._checked[row] = on
        self._summary()

    def _select(self, row: int) -> None:
        for i in range(self.grid.rowCount()):
            if self.grid.item(i, 0).data(Qt.UserRole) == row:
                self.grid.selectRow(i)
                return

    def _show_row(self) -> None:
        items = self.grid.selectedItems()
        if not items:
            self.detail.hide()
            return
        row = self.grid.item(items[0].row(), 0).data(Qt.UserRole)
        self._current = row
        r = self._entry(row)
        args = r.get("args") or {}
        self._set_editing(False)
        self.detail.show()
        self.d_head.setText(t("Fila {n}: para {to}", n=row + 2,
                              to=args.get("to") or r.get("to") or "—"))
        problem = ""
        if r["status"] == "error":
            problem = _row_message(r["errors"][0]) if r["errors"] else ""
        elif r["status"] == "review":
            problem = t("Los filtros de seguridad han avisado de algo en este correo "
                        "({warnings}). Léelo antes de incluirlo.",
                        warnings=", ".join(r["warnings"]))
        elif r["status"] == "ai_failed":
            problem = tr(bt.ROW_MESSAGES["ai_failed"])
        self.d_problem.setText(problem)
        self.d_problem.setVisible(bool(problem))
        self.d_subject.setText(args.get("subject", ""))
        self.d_body.setPlainText(args.get("body", ""))
        self.d_reviewed.blockSignals(True)
        self.d_reviewed.setChecked(row in self._reviewed)
        self.d_reviewed.blockSignals(False)
        self.d_reviewed.setVisible(r["status"] == "review")
        self.edit_btn.setVisible(r["status"] in ("ready", "review") and self.edit_row is not None)

    def _on_reviewed(self, on: bool) -> None:
        row = self._current
        if row is None:
            return
        if on:
            self._reviewed.add(row)
        else:
            self._reviewed.discard(row)
        self._checked[row] = on
        self._fill()

    def _set_editing(self, on: bool) -> None:
        self._editing = on
        self.d_subject.setReadOnly(not on)
        self.d_body.setReadOnly(not on)
        self.edit_btn.setText(t("Guardar cambios") if on else t("Editar"))

    def _toggle_edit(self) -> None:
        if not self._editing:
            self._set_editing(True)
            self.d_subject.setFocus()
            return
        row = self._current
        try:
            self.edit_row(self._prepared, row, self.d_subject.text(), self.d_body.toPlainText())
        except Exception:  # noqa: BLE001 - nunca un código interno en pantalla
            self._error(t("No se puede editar esta fila."))
            return
        # Un texto editado se vuelve a validar entero: si ahora tiene avisos, hay
        # que revisarlo otra vez.
        self._reviewed.discard(row)
        self._checked.pop(row, None)
        self._error("")
        self._fill()
        self._show_row()

    def _back(self) -> None:
        self._prepared = None
        self.review.hide()
        self.compose.show()
        self._sync_compose()

    def _approve(self) -> None:
        include = self.included()
        if not include:
            return
        if not self.settings.ui().get("lssi_notice_seen"):
            self._info(tr(LSSI))
            self.settings.set_ui(lssi_notice_seen=True)
        n = tn("1 correo", "{n} correos", len(include))
        what = (t("Se enviarán desde tu cuenta de Gmail, cada uno a su hora.")
                if self._prepared["operation"] == "gmail.send"
                else t("Se crearán como borradores en tu cuenta de Gmail."))
        if not self._ask(tr(CONFIRM, n=n, what=what)):
            return
        self.approve_btn.setEnabled(False)
        self.approve_requested.emit(self._prepared, include, set(self._reviewed) & include)

    def on_approved(self, batch_id: str) -> None:
        self.close_panel()

    def close_panel(self) -> None:
        self._prepared = None
        self.hide()
        self.closed.emit()

    # ------------------------------------------------------------ diálogos
    def _ask_dialog(self, text: str) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("Automato")
        box.setText(text)
        yes = box.addButton(t("Aprobar"), QMessageBox.AcceptRole)
        no = box.addButton(t("Cancelar"), QMessageBox.RejectRole)
        box.setDefaultButton(no)
        box.exec()
        return box.clickedButton() is yes

    def _info_dialog(self, text: str) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Automato")
        box.setText(text)
        box.addButton(t("Entendido"), QMessageBox.AcceptRole)
        box.exec()
