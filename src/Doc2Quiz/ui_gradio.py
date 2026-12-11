from pathlib import Path
import asyncio
import re
import gradio as gr
import html
from html import escape
from service.auth_service import handle_login, handle_register
from service.import_service import import_qcm_from_file
from service.qcm_parser import QcmImportError
from context import AppContext, Role, UserContext
from zoneinfo import ZoneInfo
from bson import ObjectId

from pages.page_register import render_register_page
from pages.page_sign_in import render_sign_in_page
from pages.page_homePage import render_homePage
from pages.page_choiceStudent import render_choiceEtudiant
from pages.page_QCM import render_QCM, render_qcm_html, render_loading_html, render_usage_html
from pages.page_choiceTeacher import render_choiceTeacher
from shared.qcm import enregistrer_modification, enregistrer_modifications
from service.core import expand_qcm
from Doc2Quiz.ollama_client import OllamaWrapper
from pages.page_exportQCM import render_exportQCM
from pages.page_trainingQuiz import render_training_quiz
from pages.page_quizResult import render_quiz_result
from pages.page_profil import render_profil, render_context_html
from auth import update_user_profile, delete_user_account
from db import get_db, init_indexes
from storage.generation_storage import (
    save_generation,
    append_questions,
    get_generations_for_user,
    get_questions_for_generation,
)
from storage.training_storage import (
    format_training_rows,
    get_generation_info,
    get_training_results_for_user,
    save_training_result,
)
from service.context_summary_service import (
    get_context_overview,
    get_summary_for_generation,
    reset_context,
    schedule_context_summary_refresh,
)
from Doc2Quiz.storage.feedback_storage import save_feedback
from service.history_service import ALL, build_page, document_choices, filter_generations
from shared.logging import get_logger
from shared.llm_usage import GenerationTracker, run_tracked



_logger = get_logger("ui_gradio")

from Template.MOCK_Question import get_template_quiz
from ui_export import prepare_export
css_file = Path(__file__).resolve().parent / "style.css"
custom_css = css_file.read_text(encoding="utf-8") if css_file.exists() else ""

global_theme = gr.themes.Soft(
    primary_hue=gr.themes.colors.blue,
    secondary_hue=gr.themes.colors.blue,
    font=[gr.themes.GoogleFont("Roboto"), "sans-serif"],
)

def on_go_to_qcm(file, revision, difficulty, app_context):
    if file is None:
        return gr.update(), gr.update(), gr.update(), gr.update(), app_context
    app_context.pending_file       = file
    app_context.pending_revision   = revision
    app_context.pending_difficulty = difficulty
    return (
        gr.update(visible=False),
        gr.update(visible=True),
        gr.update(visible=True),
        gr.update(visible=False),
        app_context,
    )


async def on_generate_qcm_and_display(app_context):
    tracker = GenerationTracker()
    keep = (gr.skip(),) * 6
    yield (*keep, render_loading_html(tracker.snapshot()), "")
    try:
        context_summary = None
        if app_context.is_authenticated:
            user_id = str(app_context.user.user_id)
            context_summary = await get_summary_for_generation(user_id)
        task = asyncio.create_task(
            asyncio.to_thread(
                run_tracked,
                tracker,
                app_context.generate_qcm,
                app_context.pending_file,
                revision=app_context.pending_revision,
                context_summary=context_summary,
            )
        )
        while not task.done():
            await asyncio.wait({task}, timeout=1)
            yield (*keep, render_loading_html(tracker.snapshot()), gr.skip())
        questions = task.result()
        app_context.sections = questions
        html = render_qcm_html(questions)
    except Exception as e:
        import traceback
        print(f"[ERREUR] Génération QCM : {e}", flush=True)
        html = (
            f"<p style='color:red;text-align:center;padding:30px'>"
            f"❌ Erreur lors de la génération : {escape(str(e))}</p>"
        )
        questions = []
        app_context.sections = []
        traceback.print_exc()
        yield (
            gr.update(visible=False),
            gr.update(visible=True),
            gr.update(value=html),
            questions,
            gr.update(choices=section_choices(questions), value=[]),
            app_context,
            gr.skip(),
            gr.skip(),
        )
        return

    if app_context.is_authenticated:
        try:
            doc_name = ""
            if app_context.pending_file:
                raw = getattr(app_context.pending_file, "name", str(app_context.pending_file))
                doc_name = Path(raw).name
            generation_id, questions = await save_generation(
                user_id=app_context.user.user_id,
                document_name=doc_name,
                level=app_context.pending_difficulty,
                revision=app_context.pending_revision,
                questions=questions,
            )
            app_context.generation_id = generation_id
            app_context.sections = questions
            html = render_qcm_html(questions)
        except Exception as exc:
            _logger.warning("Persistance génération échouée : %s", exc)

    q_choices = _build_question_choices(questions)
    show_feedback = bool(questions) and app_context.is_teacher

    yield (
        gr.update(visible=False),
        gr.update(visible=True),
        gr.update(value=html),
        questions,
        gr.update(choices=section_choices(questions), value=[]),
        app_context,
        gr.skip(),
        render_usage_html(tracker.snapshot()),
    )


def _build_question_choices(questions: list[dict]) -> list[tuple[str, str]]:
    """Construit les choix du sélecteur de question pour le panel feedback."""
    choices = []
    for i, q in enumerate(questions or []):
        label = f"Q{i + 1} — {q.get('question', '')[:60]}"
        value = q.get("_id") or str(i)
        choices.append((label, value))
    return choices


# Récupère les sections uniques
def section_choices(questions: list[dict]) -> list[tuple[str, str]]:
    choices = []
    seen = set()
    for question in questions or []:
        section = question.get("section", {})
        if not isinstance(section, dict):
            continue
        key = str(section.get("id") or section.get("title") or "")
        if key and key not in seen:
            seen.add(key)
            choices.append((section.get("title") or key, key))
    return choices


async def on_add_questions(questions, selected_sections, app_context):
    """Ajoute deux questions par section, persiste les nouvelles, actualise l'aperçu."""
    try:
        context_summary = None
        if app_context.is_authenticated:
            user_id = str(app_context.user.user_id)
            context_summary = await get_summary_for_generation(user_id)
        expanded = await asyncio.to_thread(
            expand_qcm,
            questions,
            OllamaWrapper(),
            level=app_context.pending_difficulty,
            revision=app_context.pending_revision,
            selected_sections=selected_sections or None,
            context_summary=context_summary,
        )

        new_questions = [q for q in expanded if q.get("is_new")]
        if new_questions and app_context.is_authenticated and app_context.generation_id:
            try:
                enriched_new = await append_questions(
                    generation_id=app_context.generation_id,
                    user_id=app_context.user.user_id,
                    new_questions=new_questions,
                )
                new_idx = 0
                for i, q in enumerate(expanded):
                    if q.get("is_new") and new_idx < len(enriched_new):
                        expanded[i] = enriched_new[new_idx]
                        new_idx += 1
            except Exception as exc:
                _logger.warning("Persistance nouvelles questions échouée : %s", exc)

        app_context.sections = expanded
        q_choices = _build_question_choices(expanded)
        return (
            render_qcm_html(expanded),
            expanded,
            gr.update(choices=section_choices(expanded)),
            app_context,
            f"**{len(expanded) - len(questions)} question(s) ajoutée(s).**",
            gr.update(choices=q_choices),
        )
    except (ValueError, RuntimeError) as error:
        q_choices = _build_question_choices(questions)
        return (
            render_qcm_html(questions),
            questions,
            gr.update(choices=section_choices(questions)),
            app_context,
            f"**Ajout impossible :** {error}",
            gr.update(choices=q_choices),
        )


def route_after_generate(app_context: AppContext):
    if not app_context or not app_context.is_authenticated:
        return (
            gr.update(visible=False),
            gr.update(visible=True),
            gr.update(visible=False),
            gr.update(visible=False),
            gr.update(visible=True),
        )
    if not app_context.is_teacher:
        return (
            gr.update(visible=False),
            gr.update(visible=False),
            gr.update(visible=True),
            gr.update(visible=False),
            gr.update(visible=False),
        )
    return (
        gr.update(visible=False),
        gr.update(visible=False),
        gr.update(visible=False),
        gr.update(visible=True),
        gr.update(visible=False),
    )


_OPTION_PREFIX = re.compile(r"^[A-Z][.)]\s*")


def option_choices(q: dict) -> list[tuple[str, str]]:
    """Choix du radio : libellé sans la lettre, valeur = option complète."""
    return [(_OPTION_PREFIX.sub("", str(o)), str(o)) for o in q.get("options", [])]


def find_correct_option(q: dict) -> str | None:
    """Retrouve la bonne option, que la réponse soit une lettre ("B") ou un texte."""
    options = [str(o) for o in q.get("options", [])]
    value = str(q.get("bonne_reponse") or q.get("correct") or "").strip()
    if not value:
        return None
    if value in options:
        return value
    for option in options:
        if _OPTION_PREFIX.sub("", option) == _OPTION_PREFIX.sub("", value):
            return option
    if len(value) == 1 or value[1] in ".)":
        index = ord(value[0].upper()) - ord("A")
        if 0 <= index < len(options):
            return options[index]
    return None


def render_answer_feedback(q: dict, choice: str, correct: str | None) -> str:
    """Correction affichée après validation (QCM ou réponse libre)."""
    if q.get("type") != "qcm":
        expected = html.escape(str(q.get("bonne_reponse") or "Non fournie"))
        return (
            "<div style='background:#eef4fb;border-left:4px solid #1B57A1;"
            "border-radius:8px;padding:14px 18px;color:#1f2937;'>"
            f"<strong>Réponse attendue :</strong><br>{expected}<br>"
            "<em>Comparez avec votre réponse (non notée).</em></div>"
        )

    if correct is None:
        title, color, background = "Bonne réponse inconnue", "#6b7280", "#f3f4f6"
        detail = ""
    elif choice == correct:
        title, color, background = "✅ Bonne réponse !", "#198754", "#eaf6ee"
        detail = ""
    else:
        title, color, background = "❌ Mauvaise réponse", "#dc3545", "#fdecee"
        detail = f"<br>La bonne réponse était : <strong>{html.escape(correct)}</strong>"

    options = [str(o) for o in q.get("options", [])]
    feedbacks = q.get("feedbacks") or []
    if choice in options and options.index(choice) < len(feedbacks):
        explanation = str(feedbacks[options.index(choice)]).strip()
        if explanation:
            detail += f"<br><br>{html.escape(explanation)}"

    return (
        f"<div style='background:{background};border-left:4px solid {color};"
        "border-radius:8px;padding:14px 18px;color:#1f2937;'>"
        f"<strong style='color:{color};'>{title}</strong>{detail}</div>"
    )


def load_question_view(questions: list, current_index: int):
    if not questions or current_index >= len(questions):
        end_html = """
            <div class="question-header-card">
                <div class="question-title">Quiz terminé !</div>
            </div>
        """
        return (
            gr.update(value=end_html),
            gr.update(visible=False),
            gr.update(choices=[], value=None),
            gr.update(visible=False),
            gr.update(value=""),
        )

    q = questions[current_index]
    num_str = f"Question {current_index + 1} -"
    question_text = html.escape(q.get("question", "")).replace("\n", "<br>")

    header_html = f"""
        <div class="question-header-card">
            <div class="question-step">{num_str}</div>
            <div class="question-title">{question_text}</div>
        </div>
    """

    if q.get("type") == "qcm":
        return (
            gr.update(value=header_html),
            gr.update(visible=True),
            gr.update(choices=option_choices(q), value=None, interactive=True),
            gr.update(visible=False),
            gr.update(value=""),
        )

    default_placeholder = (
        "Rédigez votre démarche, calculs intermédiaires et résultat final ici..."
    )
    return (
        gr.update(value=header_html),
        gr.update(visible=False),
        gr.update(choices=[], value=None),
        gr.update(visible=True),
        gr.update(
            value="",
            interactive=True,
            placeholder=q.get("placeholder", default_placeholder),
            lines=q.get("lignes", 10),
        ),
    )

async def update_profile_view(ctx: AppContext):
    user = ctx.user if ctx and ctx.user else None

    if not user:
        title_html = "<h1>Mon profil</h1><p>Non connecté</p>"
        info_html = (
            "<div class='profile-card'><p>Veuillez vous connecter pour voir votre"
            " profil.</p></div>"
        )
        history_html = ""
        return title_html, info_html, history_html

    db = get_db()
    row = await db.users.find_one(
        {"_id": ObjectId(user.user_id)},
        {"created_at": 1}
    )
    created_at = row.get("created_at") if row else None

    if created_at:
        created_at = created_at.astimezone(ZoneInfo("Europe/Paris"))

    mois = [
        "janvier", "février", "mars", "avril", "mai", "juin",
        "juillet", "août", "septembre", "octobre", "novembre", "décembre",
    ]

    membre_depuis = (
        f"Membre depuis le {created_at.day} "
        f"{mois[created_at.month - 1]} {created_at.year} "
        f"à {created_at:%H:%M}"
        if created_at else ""
    )

    initials = "".join(
        part[0].upper() for part in user.name.split()[:2]
    ) or "U"
    role_label = "Enseignant" if user.role == Role.TEACHER else "Étudiant"

    title_html = f"""
        <div class="profile-header">
            <h1>Mon profil</h1>
            <p>Statut - <strong>{role_label}</strong></p>
        </div>
    """

    info_html = f"""
        <div style="display: flex; align-items: center; gap: 15px; padding: 10px;">
            <div style="background-color: #6ba4d9; color: white; width: 50px; height: 50px; border-radius: 50%; display: flex; align-items: center; justify-content: center; font-weight: bold; font-size: 20px;">
                {html.escape(initials)}
            </div>
            <div>
                <h3 style="margin: 0;">{html.escape(user.name)}</h3>
                <p style="margin: 0; color: #555;">{html.escape(user.email)}</p>
                <p style="margin: 12px 0 0; color: #555;">{membre_depuis}</p>
            </div>
        </div>
    """

    history_html = """
        <p>Historique des sessions disponible.</p>
    """

    return title_html, info_html, history_html


def charger_question_editeur(questions: list[dict], question_index: int):
    if not questions or question_index is None:
        return "", "", ""
    item = questions[int(question_index)]
    options = item.get("options", [])
    return (
        item.get("question", ""),
        "\n".join(options),
        item.get("bonne_reponse", ""),
    )


def charger_editeur_qcm(questions: list[dict]):
    if not questions:
        return (
            gr.update(choices=[], value=None),
            *charger_question_editeur([], None),
            "",
            "Aucun QCM à modifier.",
        )
    choices = [(f"Question {index + 1}", index) for index in range(len(questions))]
    return (
        gr.update(choices=choices, value=0),
        *charger_question_editeur(questions, 0),
        "",
        "",
    )


def display_final_result(subject: str, topic: str, level: str, score: int, total: int):
    html_content = f'''
        <div class="result-recap-box">
            <h2 class="result-congrats">Félicitations, vous avez terminé le QCM</h2>
            <div class="result-info">
                <p>Matière : <span>{subject}</span></p>
                <p>Sujet : <span>{topic}</span></p>
                <p>Niveau : <span>{level}</span></p>
                <p>Score : <span class="result-score">{score}/{total}</span></p>
            </div>
        </div>
    '''
    return (
        gr.update(visible=False),
        gr.update(visible=True),
        html_content
    )


## Interface
with gr.Blocks(title="11_Doc2Quiz") as demo:
    current_session = AppContext(user=None)
    app_state = gr.State(value=current_session)
    status = gr.Markdown()

    quiz_questions_state = gr.State(value=[])
    quiz_index_state = gr.State(value=0)
    quiz_score_state = gr.State(value=0)
    quiz_validated_state = gr.State(value=False)

    result_container, result_details_html, btn_save, btn_discard, btn_profil_result = render_quiz_result()
    (
        homepage_container,
        upload_zone,
        difficulty_dropdown,
        revision_choice,
        btn_to_generate,
        btn_profil_homePage,
    ) = render_homePage()

    (
        generateQCM_container,
        loading_section,
        qcm_section,
        qcm_html_out,
        btn_generate_ok,
        btn_submit_correction,
        correction_input,
        correction_status,
        section_selector,
        btn_add_questions,
        expansion_status,
        btn_back_QCM,
        btn_profil_QCM,
        questions_store,
        current_index,
        loading_html,
        usage_html,
    ) = render_QCM(quiz_questions_state)

    register_view, reg_name, reg_fname, reg_email, reg_pwd, btn_register, btn_to_login = render_register_page()
    sign_in_container, si_email, si_pwd, btn_login, btn_goto_register = render_sign_in_page()
    revisionEtudiant_container, btn_export_student, btn_training, btn_profil_ChoiceEtudiant, student_preview_html = render_choiceEtudiant()
    (
        choiceTeacher_container,
        btn_export_teacher,
        btn_profil_ChoiceTeacher,
        question_selector,
        question_input,
        options_input,
        answer_input,
        error_input,
        save_question_button,
        modification_status,
        teacher_preview_html,
    ) = render_choiceTeacher()
    exportQCM_container, btn_exportPDF, btn_confirm_export, btn_profil_exportQCM, export_preview_html = render_exportQCM()
    training_quiz_container, btn_quit, question_header_html, qcm_block, qcm_radio, free_text_block, free_text_input, btn_validate, feedback_html, btn_profil_trainingQuiz = render_training_quiz()
    (
       profil_container,
       btn_quit_profil,
       profil_title_html,
       user_info_html,
       btn_edit_profile,
       history_info_html,
       btn_delete_history,
       btn_delete_profile,
       view_profile_box,
       edit_profile_box,
       edit_fname,
       edit_name,
       edit_email,
       edit_pwd,
       btn_save_profile,
       btn_cancel_edit,
       history,
       context,
       trainings,
   ) = render_profil()

    async def notify_saved(ctx: AppContext):
        if ctx.generation_id:
            gr.Info("Le QCM est bien sauvegardé dans votre profil.")
        else:
            gr.Warning("Le QCM n'a pas pu être sauvegardé.")


    btn_to_login.click(
        fn=lambda: (gr.update(visible=False), gr.update(visible=True)),
        inputs=None,
        outputs=[register_view, sign_in_container]
    )

    btn_goto_register.click(
        fn=lambda: (gr.update(visible=False), gr.update(visible=True)),
        inputs=None,
        outputs=[sign_in_container, register_view]
    )

    btn_to_generate.click(
        fn=on_go_to_qcm,
        inputs=[upload_zone, revision_choice, difficulty_dropdown, app_state],
        outputs=[
            homepage_container,
            generateQCM_container,
            loading_section,
            qcm_section,
            app_state,
        ],
    ).then(
        fn=on_generate_qcm_and_display,
        inputs=[app_state],
        outputs=[
            loading_section,
            qcm_section,
            qcm_html_out,
            quiz_questions_state,
            section_selector,
            app_state,
            loading_html,
            usage_html,
        ],
        show_progress="hidden",
    )

    btn_add_questions.click(
        fn=on_add_questions,
        inputs=[quiz_questions_state, section_selector, app_state],
        outputs=[
            qcm_html_out,
            quiz_questions_state,
            section_selector,
            app_state,
            expansion_status,
        ],
    )

    # Appliquer une correction sur une question 
    async def appliquer_correction_question(app_context, questions, question_index, erreur):
        if not questions:
            return "", questions, "", "Aucune question disponible."
        if not erreur or not erreur.strip():
            return "", questions, "", "Veuillez préciser une modification."

        updated_questions, _, _, _, message = await asyncio.to_thread(
            enregistrer_modification,
            questions,
            question_index,
            erreur,
        )

        if app_context and app_context.is_authenticated:
            try:
                feedback_id = await save_feedback(
                    user_id=app_context.user.user_id,
                    generation_id=app_context.generation_id or "",
                    feedback_type="correction",
                    contenu=erreur.strip(),
                    question_id=(
                        questions[question_index].get("_id")
                        if 0 <= question_index < len(questions)
                        else None
                    ),
                )
                _logger.info(
                    "Correction ciblée stockée | user=%s feedback=%s",
                    app_context.user.user_id,
                    feedback_id,
                )
                schedule_context_summary_refresh(app_context.user.user_id)
            except Exception as exc:
                _logger.warning("Stockage du retour ciblé échoué : %s", exc)

        return (
            gr.update(value=render_qcm_html(
                updated_questions,
                current_index=question_index,
                total_questions=len(updated_questions),
            )),
            updated_questions,
            "",
            message,
        )

    btn_submit_correction.click(
        fn=appliquer_correction_question,
        inputs=[app_state, quiz_questions_state, current_index, correction_input],
        outputs=[
            qcm_html_out,
            quiz_questions_state,
            correction_input,
            correction_status,
        ],
    )

    btn_back_QCM.click(
        fn=lambda: (
            gr.update(visible=True),
            gr.update(visible=False),
            gr.update(visible=True),
            gr.update(visible=False),
        ),
        inputs=None,
        outputs=[
            homepage_container,
            generateQCM_container,
            loading_section,
            qcm_section,
        ],
    )

    def show_export_preview(questions):
        if not questions:
            return "<p style='text-align:center;color:#888'>Aucun QCM à afficher.</p>"
        return (
            "<div style='max-height:520px;overflow-y:auto;'>"
            + render_qcm_html(questions, current_index=None)
            + "</div>"
        )


    quiz_questions_state.change(
    fn=show_export_preview,
    inputs=[quiz_questions_state],
    outputs=[teacher_preview_html],
)


    export_io = dict(
        inputs=[btn_exportPDF, quiz_questions_state, app_state],
        outputs=[btn_confirm_export],
    )

    btn_export_student.click(
        fn=lambda: (gr.update(visible=False), gr.update(visible=True)),
        inputs=None,
        outputs=[revisionEtudiant_container, exportQCM_container]
    ).then(
        fn=show_export_preview,
        inputs=[quiz_questions_state],
        outputs=[export_preview_html],
    ).then(
        fn=prepare_export,
        **export_io
    ).then(
        fn=notify_saved,
        inputs=[app_state],
        outputs=None
    )


    btn_export_teacher.click(
        fn=lambda: (gr.update(visible=False), gr.update(visible=True)),
        inputs=None,
        outputs=[choiceTeacher_container, exportQCM_container]
    ).then(
        fn=show_export_preview,
        inputs=[quiz_questions_state],
        outputs=[export_preview_html],
    ).then(
        fn=prepare_export,
        **export_io
    ).then(
        fn=notify_saved,
        inputs=[app_state],
        outputs=None
    )

    btn_exportPDF.change(fn=prepare_export, **export_io)

    target_profil_view = profil_container
    profil_navigation = [
        (btn_profil_result, result_container),
        (btn_profil_homePage, homepage_container),
        (btn_profil_QCM, generateQCM_container),
        (btn_profil_ChoiceEtudiant, revisionEtudiant_container),
        (btn_profil_ChoiceTeacher,  choiceTeacher_container),
        (btn_profil_exportQCM,      exportQCM_container),
        (btn_profil_trainingQuiz,   training_quiz_container),
    ]

    history_outputs = [
        history.table, history.page_label, history.page_state, history.ids_state,
        history.selected_state, history.selected_label, history.btn_open,
        history.btn_prev, history.btn_next, history.status, history.filter_document,
        history.btn_train,
    ]
    history_filters = [history.filter_document, history.filter_from, history.filter_to]

    async def history_view(ctx, page, document=ALL, date_from="", date_to=""):
        hint = "Cliquez sur une ligne pour la sélectionner."
        if not ctx or not ctx.user:
            return (
                [], "Aucun QCM enregistré.", 1, [], None, hint,
                gr.update(interactive=False), gr.update(interactive=False),
                gr.update(interactive=False), "",
                gr.update(choices=[("Tous les supports", ALL)], value=ALL),
                gr.update(interactive=False),
            )
        all_gens = await get_generations_for_user(ctx.user.user_id)
        try:
            filtered, msg = filter_generations(all_gens, document, date_from, date_to), ""
        except ValueError as exc:
            filtered, msg = all_gens, f"❌ {exc}"
        rows, ids, page, label, has_prev, has_next = build_page(filtered, page)
        return (
            rows, label, page, ids, None, hint,
            gr.update(interactive=False),
            gr.update(interactive=has_prev), gr.update(interactive=has_next),
            msg,
            gr.update(choices=document_choices(all_gens), value=document),
            gr.update(interactive=False),
        )

    context_outputs = [context.container, context.summary_html, context.status]

    async def context_view(ctx):
        if not ctx or not ctx.is_authenticated:
            return gr.update(visible=False), render_context_html({}), ""
        overview = await get_context_overview(str(ctx.user.user_id))
        return gr.update(visible=True), render_context_html(overview), ""

    training_outputs = [
        trainings.table, trainings.selected_label, trainings.btn_retrain,
        trainings.status, trainings.ids_state, trainings.selected_state,
    ]

    async def training_view(ctx):
        results = []
        if ctx and ctx.user:
            results = await get_training_results_for_user(ctx.user.user_id)
        rows, ids = format_training_rows(results)
        label = (
            "Cliquez sur une ligne pour la sélectionner."
            if rows else "Aucun entraînement enregistré."
        )
        return rows, label, gr.update(interactive=False), "", ids, None

    async def go_to_profil(ctx):
        t_html, u_html, h_html = await update_profile_view(ctx)
        view = await history_view(ctx, 1)
        ctx_view = await context_view(ctx)
        trainings_view = await training_view(ctx)
        return (
            gr.update(visible=False),
            gr.update(visible=True),
            t_html, u_html, h_html,
            *view,
            *ctx_view,
            *trainings_view,
        )

    for btn, current_page in profil_navigation:
        btn.click(
            fn=go_to_profil,
            inputs=[app_state],
            outputs=[
                current_page,
                target_profil_view,
                profil_title_html,
                user_info_html,
                history_info_html,
                *history_outputs,
                *context_outputs,
                *training_outputs,
            ],
        )

    async def on_history_filter(ctx, document, d_from, d_to):
        return await history_view(ctx, 1, document, d_from, d_to)

    async def on_history_reset(ctx):
        view = await history_view(ctx, 1)
        return (*view, "", "")

    async def on_history_prev(ctx, page, document, d_from, d_to):
        return await history_view(ctx, page - 1, document, d_from, d_to)

    async def on_history_next(ctx, page, document, d_from, d_to):
        return await history_view(ctx, page + 1, document, d_from, d_to)

    def on_history_select(ids, evt: gr.SelectData):
        row = evt.index[0]
        if row >= len(ids):
            return gr.skip(), gr.skip(), gr.skip(), gr.skip()
        support = evt.row_value[1] if evt.row_value else ""
        return (
            ids[row], f"Sélectionné : **{support}**",
            gr.update(interactive=True), gr.update(interactive=True),
        )

    async def on_open_saved_qcm(ctx, generation_id):
        if not ctx or not ctx.user or not generation_id:
            return ctx, gr.skip(), gr.update(), gr.update(), "⚠️ Sélectionnez d'abord un QCM."
        questions = await get_questions_for_generation(generation_id, ctx.user.user_id)
        if questions is None:
            return ctx, gr.skip(), gr.update(), gr.update(), "⛔ Accès refusé ou QCM introuvable."
        ctx.generation_id = generation_id
        ctx.sections = questions
        return ctx, questions, gr.update(visible=False), gr.update(visible=True), ""

    history.btn_apply.click(
        fn=on_history_filter,
        inputs=[app_state, *history_filters],
        outputs=history_outputs,
    )
    history.btn_reset.click(
        fn=on_history_reset,
        inputs=[app_state],
        outputs=[*history_outputs, history.filter_from, history.filter_to],
    )
    history.btn_prev.click(
        fn=on_history_prev,
        inputs=[app_state, history.page_state, *history_filters],
        outputs=history_outputs,
    )
    history.btn_next.click(
        fn=on_history_next,
        inputs=[app_state, history.page_state, *history_filters],
        outputs=history_outputs,
    )
    history.table.select(
        fn=on_history_select,
        inputs=[history.ids_state],
        outputs=[history.selected_state, history.selected_label, history.btn_open, history.btn_train],
    )
    history.btn_open.click(
        fn=on_open_saved_qcm,
        inputs=[app_state, history.selected_state],
        outputs=[app_state, quiz_questions_state, profil_container,
                 exportQCM_container, history.status],
    ).then(
        fn=show_export_preview,
        inputs=[quiz_questions_state],
        outputs=[export_preview_html],
    ).then(fn=prepare_export, **export_io)

    async def on_import_qcm(ctx, file):
        skip_all = [gr.skip()] * len(history_outputs)
        # app_state, questions, profil, page étudiant, page enseignant
        stay = [gr.skip()] * 5
        if not ctx or not ctx.user:
            return ("⚠️ Connectez-vous pour importer un QCM.", *skip_all, gr.skip(), *stay)
        if file is None:
            return ("⚠️ Choisissez d'abord un fichier.", *skip_all, gr.skip(), *stay)
        try:
            result = await import_qcm_from_file(ctx.user.user_id, file)
        except QcmImportError as exc:
            return (f"❌ {html.escape(str(exc))}", *skip_all, gr.skip(), *stay)
        except Exception as exc:
            _logger.warning("Import échoué : %s", exc)
            return ("❌ Erreur inattendue pendant l'import.", *skip_all, gr.skip(), *stay)

        msg = f"✅ QCM importé : {len(result.questions)} question(s)."
        gr.Info(msg)
        if result.warnings:
            details = "<br>".join(html.escape(w) for w in result.warnings)
            msg += f"<br>⚠️ {len(result.warnings)} question(s) ignorée(s) :<br>{details}"
            gr.Warning(f"{len(result.warnings)} question(s) ignorée(s), détail dans le profil.")

        # Le QCM importé devient le QCM courant
        ctx.generation_id = result.generation_id
        ctx.sections = result.questions
        ctx.pending_file = file  # sert à nommer le fichier exporté

        view = await history_view(ctx, 1)
        return (
            msg, *view, None,
            ctx,
            result.questions,
            gr.update(visible=False),                # profil
            gr.update(visible=not ctx.is_teacher),   # page étudiant
            gr.update(visible=ctx.is_teacher),       # page enseignant
        )

    history.btn_import.click(
        fn=on_import_qcm,
        inputs=[app_state, history.import_file],
        outputs=[
            history.import_status, *history_outputs, history.import_file,
            app_state, quiz_questions_state, profil_container,
            revisionEtudiant_container, choiceTeacher_container,
        ],
    ).then(
        fn=show_export_preview,
        inputs=[quiz_questions_state],
        outputs=[student_preview_html],
    ).then(
        fn=charger_editeur_qcm,
        inputs=[quiz_questions_state],
        outputs=[
            question_selector, question_input, options_input,
            answer_input, error_input, modification_status,
        ],
    )

    def on_start_training(type_rev, questions):
        data = questions or get_template_quiz(type_rev or "Questions de cours")
        idx = 0
        h_up, qcm_v, radio_u, free_v, text_u = load_question_view(data, idx)
        return (
            gr.update(visible=False),
            gr.update(visible=True),
            data, idx,
            h_up, qcm_v, radio_u, free_v, text_u,
            0, False,                                  # score, question validée
            gr.update(value="", visible=False),        # correction
            gr.update(value="Valider mon choix"),
        )

    btn_training.click(
        fn=on_start_training,
        inputs=[revision_choice, quiz_questions_state],
        outputs=[
            revisionEtudiant_container, training_quiz_container,
            quiz_questions_state, quiz_index_state,
            question_header_html, qcm_block, qcm_radio, free_text_block, free_text_input,
            quiz_score_state, quiz_validated_state, feedback_html, btn_validate,
        ]
    ).then(
        fn=notify_saved,
        inputs=[app_state],
        outputs=None
    )

    async def on_validate_answer(ctx, questions, index, score, validated, choice, free_text):
        # Sorties : index, score, validée, énoncé, bloc QCM, radio, bloc libre,
        # texte libre, correction, bouton, page entraînement, page résultat, récap
        unchanged = [gr.skip()] * 13
        if not questions or index >= len(questions):
            gr.Warning("Aucune question à valider.")
            return tuple(unchanged)

        # Premier clic : on corrige la question affichée
        if not validated:
            q = questions[index]
            is_qcm = q.get("type") == "qcm"
            if is_qcm and not choice:
                gr.Warning("Sélectionnez une réponse.")
                return tuple(unchanged)
            if not is_qcm and not (free_text or "").strip():
                gr.Warning("Rédigez votre réponse.")
                return tuple(unchanged)

            correct = find_correct_option(q) if is_qcm else None
            if is_qcm and correct is not None and choice == correct:
                score += 1
            label = "Question suivante" if index + 1 < len(questions) else "Voir mon résultat"
            result = list(unchanged)
            result[1] = score
            result[2] = True
            result[5] = gr.update(interactive=False)
            result[7] = gr.update(interactive=False)
            result[8] = gr.update(value=render_answer_feedback(q, choice, correct), visible=True)
            result[9] = gr.update(value=label)
            return tuple(result)

        # Second clic : question suivante
        next_index = index + 1
        reset_button = gr.update(value="Valider mon choix")
        hidden_feedback = gr.update(value="", visible=False)
        if next_index < len(questions):
            h_up, qcm_v, radio_u, free_v, text_u = load_question_view(questions, next_index)
            return (
                next_index, score, False,
                h_up, qcm_v, radio_u, free_v, text_u,
                hidden_feedback, reset_button,
                gr.skip(), gr.skip(), gr.skip(),
            )

        # Fin du quiz : page de résultat
        total = sum(1 for q in questions if q.get("type") == "qcm")
        # Les questions d'exemple (sans "_id") ne sont pas enregistrées
        if ctx.is_authenticated and ctx.generation_id and any(q.get("_id") for q in questions):
            try:
                await save_training_result(
                    ctx.user.user_id, ctx.generation_id, score, total
                )
            except Exception as exc:
                _logger.warning("Enregistrement du score échoué : %s", exc)
                gr.Warning("Votre score n'a pas pu être enregistré.")
        subject = Path(str(ctx.pending_file)).stem if ctx.pending_file else "—"
        training_page, result_page, recap = display_final_result(
            html.escape(subject),
            html.escape(ctx.pending_revision or "—"),
            html.escape(ctx.pending_difficulty or "—"),
            score,
            total,
        )
        return (
            index, score, False,
            gr.skip(), gr.skip(), gr.skip(), gr.skip(), gr.skip(),
            hidden_feedback, reset_button,
            training_page, result_page, recap,
        )

    btn_validate.click(
        fn=on_validate_answer,
        inputs=[
            app_state, quiz_questions_state, quiz_index_state, quiz_score_state,
            quiz_validated_state, qcm_radio, free_text_input,
        ],
        outputs=[
            quiz_index_state, quiz_score_state, quiz_validated_state,
            question_header_html, qcm_block, qcm_radio, free_text_block, free_text_input,
            feedback_html, btn_validate,
            training_quiz_container, result_container, result_details_html,
        ],
    )

    btn_save.click(
        fn=notify_saved,
        inputs=[app_state],
        outputs=None,
    ).then(
        fn=lambda: (gr.update(visible=False), gr.update(visible=True)),
        inputs=None,
        outputs=[result_container, homepage_container],
    )

    async def on_train_from_profile(ctx, generation_id):
        # Sorties : app_state, profil, puis les 13 sorties de on_start_training
        # (sans la page de choix) et le message d'erreur
        def failure(message):
            return (*[gr.skip()] * 14, message)

        if not ctx or not ctx.user or not generation_id:
            return failure("⚠️ Sélectionnez d'abord un QCM.")
        info = await get_generation_info(generation_id, ctx.user.user_id)
        questions = await get_questions_for_generation(generation_id, ctx.user.user_id)
        if info is None or not questions:
            return failure("⛔ QCM introuvable (il a peut-être été supprimé).")

        ctx.generation_id = generation_id
        ctx.sections = questions
        ctx.pending_file = info.get("document_name") or None
        ctx.pending_revision = info.get("revision") or ""
        ctx.pending_difficulty = info.get("level") or ""

        _, *start = on_start_training(ctx.pending_revision, questions)
        return (ctx, gr.update(visible=False), *start, "")

    training_start_outputs = [
        training_quiz_container, quiz_questions_state, quiz_index_state,
        question_header_html, qcm_block, qcm_radio, free_text_block, free_text_input,
        quiz_score_state, quiz_validated_state, feedback_html, btn_validate,
    ]

    for button, selected, message in (
        (history.btn_train, history.selected_state, history.status),
        (trainings.btn_retrain, trainings.selected_state, trainings.status),
    ):
        button.click(
            fn=on_train_from_profile,
            inputs=[app_state, selected],
            outputs=[app_state, profil_container, *training_start_outputs, message],
        ).then(
            fn=show_export_preview,
            inputs=[quiz_questions_state],
            outputs=[student_preview_html],
        ).then(
            fn=charger_editeur_qcm,
            inputs=[quiz_questions_state],
            outputs=[
                question_selector, question_input, options_input,
                answer_input, error_input, modification_status,
            ],
        )

    def on_training_select(ids, evt: gr.SelectData):
        row = evt.index[0]
        if row >= len(ids):
            return gr.skip(), gr.skip(), gr.skip()
        support = evt.row_value[1] if evt.row_value else ""
        return ids[row], f"Sélectionné : **{support}**", gr.update(interactive=True)

    trainings.table.select(
        fn=on_training_select,
        inputs=[trainings.ids_state],
        outputs=[trainings.selected_state, trainings.selected_label, trainings.btn_retrain],
    )

    def check_register_fields(n, fn, e, p):
        return gr.update(interactive=bool(n and fn and e and p))

    gr.on(
        triggers=[reg_name.change, reg_fname.change, reg_email.change, reg_pwd.change],
        fn=check_register_fields,
        inputs=[reg_name, reg_fname, reg_email, reg_pwd],
        outputs=[btn_register]
    )

    def check_login_fields(e, p):
        return gr.update(interactive=bool(e and p))

    gr.on(
        triggers=[si_email.change, si_pwd.change],
        fn=check_login_fields,
        inputs=[si_email, si_pwd],
        outputs=[btn_login]
    )

    def on_quit_training(ctx):
        teacher = bool(ctx and ctx.is_authenticated and ctx.is_teacher)
        return (
            gr.update(visible=not teacher),
            gr.update(visible=teacher),
            gr.update(visible=False),
        )

    btn_quit.click(
        fn=on_quit_training,
        inputs=[app_state],
        outputs=[revisionEtudiant_container, choiceTeacher_container, training_quiz_container]
    )

    btn_generate_ok.click(
        fn=route_after_generate,
        inputs=[app_state],
        outputs=[
            homepage_container,
            generateQCM_container,
            revisionEtudiant_container,
            choiceTeacher_container,
            sign_in_container,
        ],
    )

    btn_generate_ok.click(
        fn=charger_editeur_qcm,
        inputs=[quiz_questions_state],
        outputs=[
            question_selector,
            question_input,
            options_input,
            answer_input,
            error_input,
            modification_status,
        ],
    )

    btn_generate_ok.click(
        fn=show_export_preview,
        inputs=[quiz_questions_state],
        outputs=[student_preview_html],
    )

    question_selector.change(
        fn=charger_question_editeur,
        inputs=[quiz_questions_state, question_selector],
        outputs=[question_input, options_input, answer_input],
    )

    async def save_existing_corrections(app_context, questions, corrections):
        _logger.info(
            "Clic correction IA | authentifie=%s correction_vide=%s",
            bool(app_context and app_context.is_authenticated),
            not bool(corrections and corrections.strip()),
        )
        if app_context and app_context.is_authenticated and corrections and corrections.strip():
            try:
                feedback_id = await save_feedback(
                    user_id=app_context.user.user_id,
                    generation_id=app_context.generation_id or "",
                    feedback_type="correction",
                    contenu=corrections.strip(),
                    question_id=None,
                )
                _logger.info(
                    "Correction stockée | user=%s feedback=%s",
                    app_context.user.user_id,
                    feedback_id,
                )
                schedule_context_summary_refresh(app_context.user.user_id)
            except Exception as exc:
                _logger.warning("Stockage du retour de correction échoué : %s", exc)

        updated, question, options, answer, message = await asyncio.to_thread(
            enregistrer_modifications,
            questions,
            corrections,
        )
        return updated, question, options, answer, message

    save_question_button.click(
        fn=save_existing_corrections,
        inputs=[app_state, quiz_questions_state, error_input],
        outputs=[
            quiz_questions_state,
            question_input,
            options_input,
            answer_input,
            modification_status,
        ],
    )

    btn_discard.click(
        fn=lambda: (gr.update(visible=False), gr.update(visible=True)),
        inputs=None,
        outputs=[result_container, homepage_container]
    )

    btn_quit_profil.click(
        fn=lambda: (gr.update(visible=False), gr.update(visible=True)),
        inputs=None,
        outputs=[profil_container, homepage_container],
    )

    async def on_login_submit(ctx, email, pwd):
        try:
            updated_ctx, msg = await handle_login(ctx, email, pwd)
            print(
                f"[SESSION ACTIVE] ID: {updated_ctx.user.user_id} | Nom:"
                f" {updated_ctx.user.name} | Rôle: {updated_ctx.user.role}",
                flush=True,
            )
            gr.Info(msg)
            return (
                updated_ctx,
                gr.update(value="", visible=False),
                gr.update(visible=False),
                gr.update(visible=True),
            )
        except Exception as e:
            return (
                ctx,
                gr.update(value=f"❌ {e}", visible=True),
                gr.update(visible=True),
                gr.update(visible=False),
            )

    btn_login.click(
        fn=on_login_submit,
        inputs=[app_state, si_email, si_pwd],
        outputs=[app_state, status, sign_in_container, homepage_container],
    )

    async def on_register_submit(ctx, email, pwd, name, fname):
        print(f"--> [REGISTER] Création pour : {email} ({fname} {name})", flush=True)
        try:
            updated_ctx, msg = await handle_register(ctx, email, pwd, name, fname)
            print(f"--> [REGISTER OK] !", flush=True)
            return (
                updated_ctx,
                gr.update(value=f"{msg}", visible=True),
                gr.update(visible=False),
                gr.update(visible=True),
            )
        except Exception as e:
            print(f"--> [REGISTER ERREUR] {e}", flush=True)
            return (
                ctx,
                gr.update(value=f"❌ Erreur : {e}", visible=True),
                gr.update(visible=True),
                gr.update(visible=False),
            )

    btn_register.click(
        fn=on_register_submit,
        inputs=[app_state, reg_email, reg_pwd, reg_name, reg_fname],
        outputs=[app_state, status, register_view, sign_in_container],
    )

    def open_edit_mode(ctx: AppContext):
        if not ctx or not ctx.user:
            return (
                gr.update(visible=True),
                gr.update(visible=False),
                "", "", "", "",
            )
        names = ctx.user.name.split(" ", 1)
        first_name = names[0]
        last_name = names[1] if len(names) > 1 else ""
        return (
            gr.update(visible=False),
            gr.update(visible=True),
            first_name,
            last_name,
            ctx.user.email,
            "",
        )

    btn_edit_profile.click(
        fn=open_edit_mode,
        inputs=[app_state],
        outputs=[
            view_profile_box,
            edit_profile_box,
            edit_fname,
            edit_name,
            edit_email,
            edit_pwd,
        ],
    )

    btn_cancel_edit.click(
        fn=lambda: (gr.update(visible=True), gr.update(visible=False)),
        inputs=None,
        outputs=[view_profile_box, edit_profile_box],
    )

    async def on_save_profile(ctx: AppContext, fname, lname, email, new_pwd):
        try:
            updated_user = await update_user_profile(
                user_id=ctx.user.user_id,
                first_name=fname,
                last_name=lname,
                email=email,
                new_password=new_pwd,
            )
            ctx.user = updated_user
            t_html, u_html, h_html = await update_profile_view(ctx)
            return (
                ctx,
                gr.update(visible=True),
                gr.update(visible=False),
                t_html,
                u_html,
                gr.update(value="✅ Profil mis à jour avec succès !", visible=True),
            )
        except Exception as e:
            return (
                ctx,
                gr.update(visible=False),
                gr.update(visible=True),
                gr.update(),
                gr.update(),
                gr.update(value=f"❌ Erreur : {e}", visible=True),
            )

    btn_save_profile.click(
        fn=on_save_profile,
        inputs=[app_state, edit_fname, edit_name, edit_email, edit_pwd],
        outputs=[
            app_state,
            view_profile_box,
            edit_profile_box,
            profil_title_html,
            user_info_html,
            status,
        ],
    )

    confirmation_suppression = gr.Checkbox(value=False, visible=False)

    async def on_delete_profile(ctx: AppContext, confirmed: bool):
        if not confirmed:
            return ctx, gr.skip(), gr.skip(), gr.skip()

        if not ctx or not ctx.user:
            return (
                ctx,
                gr.update(visible=True),
                gr.update(visible=False),
                gr.update(value="❌ Erreur : aucun utilisateur connecté.", visible=True),
            )

        try:
            await delete_user_account(ctx.user.user_id)
            cleared_ctx = AppContext(user=None)
            return (
                cleared_ctx,
                gr.update(visible=False),
                gr.update(visible=True),
                gr.update(value="✅ Votre compte a été définitivement supprimé.", visible=True),
            )
        except Exception as e:
            return (
                ctx,
                gr.update(visible=True),
                gr.update(visible=False),
                gr.update(value=f"❌ Erreur lors de la suppression : {e}", visible=True),
            )

    btn_delete_profile.click(
        fn=on_delete_profile,
        inputs=[app_state, confirmation_suppression],
        outputs=[
            app_state,
            profil_container,
            sign_in_container,
            status,
        ],
        js="""(ctx, confirmed) => {
            const confirmation = window.confirm(
                "Voulez-vous vraiment supprimer votre compte ? "
                + "Cette action est définitive."
            );
            return [ctx, confirmation];
        }""",
    )

    context_confirmation = gr.Checkbox(value=False, visible=False)

    async def on_reset_context(ctx: AppContext, confirmed: bool):
        if not confirmed:
            return gr.skip(), gr.skip()
        if not ctx or not ctx.is_authenticated:
            return gr.skip(), "❌ Vous devez être connecté pour réinitialiser votre contexte."
        user_id = str(ctx.user.user_id)
        try:
            deleted = await reset_context(user_id, confirmed=confirmed)
        except Exception as exc:
            _logger.warning("Réinitialisation du contexte échouée : %s", exc)
            return gr.skip(), f"❌ Réinitialisation impossible : {exc}"
        overview = await get_context_overview(user_id)
        return (
            render_context_html(overview),
            f"✅ Contexte réinitialisé ({deleted} retour{'s' if deleted > 1 else ''} supprimé{'s' if deleted > 1 else ''}).",
        )

    context.btn_reset.click(
        fn=on_reset_context,
        inputs=[app_state, context_confirmation],
        outputs=[context.summary_html, context.status],
        js="""(ctx, confirmed) => {
            const confirmation = window.confirm(
                "Voulez-vous vraiment réinitialiser votre contexte ? "
                + "Tous vos retours (rejets, corrections, notations) et le résumé "
                + "associé seront définitivement supprimés."
            );
            return [ctx, confirmation];
        }""",
    )

    demo.load(fn=init_indexes)

if __name__ == "__main__":
    demo.launch(
        server_name="0.0.0.0",
        server_port=7860,
        theme=global_theme,
        css=custom_css,
               head="""
            <script>
              (function () {
                const url = new URL(window.location.href);
                if (url.searchParams.get("__theme") !== "light") {
                  url.searchParams.set("__theme", "light");
                  window.location.replace(url.href);
                }
              })();
            </script>
            <script>
              MathJax = { tex: { inlineMath: [["$","$"],["\\\\(","\\\\)"]] } };
            </script>
            <script src="https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-chtml.js"></script>
        """,
        share=False,
    )