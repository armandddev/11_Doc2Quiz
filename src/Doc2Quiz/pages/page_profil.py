from dataclasses import dataclass
import html
import re
import gradio as gr
from service.history_service import ALL, HISTORY_HEADERS
from storage.training_storage import TRAINING_HEADERS

@dataclass
class HistoryComponents:
    filter_document: object
    filter_from: object
    filter_to: object
    btn_apply: object
    btn_reset: object
    table: object
    btn_prev: object
    page_label: object
    btn_next: object
    selected_label: object
    btn_open: object
    status: object
    page_state: object
    ids_state: object
    selected_state: object
    import_file: object
    btn_import: object
    import_status: object
    btn_train: object


@dataclass
class TrainingComponents:
    table: object
    selected_label: object
    btn_retrain: object
    status: object
    ids_state: object
    selected_state: object


def render_training_history_section():
    with gr.Column(elem_id="training_history_section"):
        gr.HTML('<h3 style="font-size:1.25rem;font-weight:600;margin:20px 0 10px 0;">Mes entraînements</h3>')
        table = gr.Dataframe(
            headers=TRAINING_HEADERS, value=[], interactive=False, wrap=True
        )
        selected_label = gr.Markdown("Aucun entraînement enregistré.")
        btn_retrain = gr.Button("Se réentraîner", variant="primary", interactive=False)
        status = gr.Markdown()
        ids_state = gr.State([])
        selected_state = gr.State(None)
    return TrainingComponents(
        table, selected_label, btn_retrain, status, ids_state, selected_state
    )


def render_history_section():
    with gr.Column(elem_id="history_section"):
        gr.HTML('<h3 style="font-size:1.25rem;font-weight:600;margin:20px 0 10px 0;">Mes QCM enregistrés</h3>')
        import_file = gr.File(
            label="Importer un QCM",
            file_types=[".txt", ".gift", ".xml"],
            file_count="single",
        )
        btn_import = gr.Button("Importer le QCM")
        import_status = gr.Markdown()
        with gr.Row(visible=False):
            filter_document = gr.Dropdown(
                label="Support", choices=[("Tous les supports", ALL)], value=ALL
            )
            filter_from = gr.Textbox(label="Du (JJ/MM/AAAA)")
            filter_to = gr.Textbox(label="Au (JJ/MM/AAAA)")
        with gr.Row(visible=False):
            btn_apply = gr.Button("Filtrer", variant="primary")
            btn_reset = gr.Button("Réinitialiser")
        table = gr.Dataframe(
            headers=HISTORY_HEADERS, value=[], interactive=False, wrap=True
        )
        with gr.Row():
            btn_prev = gr.Button("◀ Précédent", interactive=False)
            page_label = gr.Markdown("Aucun QCM enregistré.")
            btn_next = gr.Button("Suivant ▶", interactive=False)
        selected_label = gr.Markdown("Cliquez sur une ligne pour la sélectionner.")
        with gr.Row():
            btn_open = gr.Button("Rouvrir / Télécharger", variant="primary", interactive=False)
            btn_train = gr.Button("S'entraîner", variant="primary", interactive=False)
        status = gr.Markdown()
        page_state = gr.State(1)
        ids_state = gr.State([])
        selected_state = gr.State(None)
    return HistoryComponents(
        filter_document, filter_from, filter_to, btn_apply, btn_reset, table,
        btn_prev, page_label, btn_next, selected_label, btn_open, status,
        page_state, ids_state, selected_state,
        import_file, btn_import, import_status,
        btn_train,
    )


@dataclass
class ContextComponents:
    container: object
    summary_html: object
    btn_reset: object
    status: object


def render_context_html(overview: dict) -> str:
    """Bloc « Mon contexte » à partir de get_context_overview()."""
    if not overview or not overview.get("has_context"):
        return (
            '<p style="margin:0;color:#6b7280;">Aucun contexte établi. '
            "Vos prochains retours (rejets, corrections, notations) "
            "permettront au système d'apprendre vos attentes.</p>"
        )

    nb = overview.get("nb_retours_utilises", 0)
    retours = f"{nb} retour{'s' if nb > 1 else ''} pris en compte"
    date_maj = overview.get("date_maj") or "date inconnue"
    resume = html.escape(overview.get("resume", ""))
    resume = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", resume)
    return (
        f'<p style="margin:0 0 8px 0;font-size:0.875rem;color:#6b7280;">'
        f"Mis à jour le {html.escape(date_maj)} · {retours}</p>"
        f'<div style="white-space:pre-line;background:#f9fafb;border:1px solid #e5e7eb;'
        f'border-radius:8px;padding:12px;color:#1f2937;">{resume}</div>'
    )


def render_context_section():
    with gr.Column(elem_id="context_section", visible=False) as container:
        gr.HTML('<h3 style="font-size:1.25rem;font-weight:600;margin:20px 0 10px 0;">Mon contexte</h3>')
        gr.HTML(
            '<p style="margin:0 0 10px 0;font-size:0.875rem;color:#6b7280;">'
            "Ce que le système a appris de vos retours. Ce résumé est ajouté "
            "en tête de chaque génération.</p>"
        )
        summary_html = gr.HTML(render_context_html({}))
        btn_reset = gr.Button(
            "Réinitialiser mon contexte",
            elem_id="btn_reset_context",
            variant="secondary",
        )
        status = gr.Markdown()
    return ContextComponents(container, summary_html, btn_reset, status)


def render_profil():
  with gr.Column(visible=False) as profil_container:
    with gr.Row(elem_id="training_header_row"):
      btn_quit = gr.Button("← Retour", elem_id="btn_back")
      
      gr.HTML(
          """
                <div style="width: 100%; text-align: center;">
                    <h1 style="font-size: 3rem; font-weight: 800; letter-spacing: 0.35em; color: #000000; margin: 0;">
                        DOC<span style="color: #1B57A1">2</span>QUIZ
                    </h1>
                </div>
                """
      )
      btn_profil_trainingQuiz = gr.Button(
          "👤 Mon profil", elem_id="btn_profil"
      )

    

    profil_title_html = gr.HTML(
        """
            <div style="margin: 20px 0 15px 0;">
                <h1 style="font-size: 2.8rem; font-weight: 700; color: #000000; margin: 0; line-height: 1.1;">
                    Mon profil
                </h1>
                <p style="font-size: 1.1rem; color: #000000; margin: 6px 0 0 0; font-weight: 400;">
                    Statut - Chargement...
                </p>
            </div>
            """,
        elem_id="profil_title_section",
    )

    # 1. Vue d'affichage normale du profil
    with gr.Column(visible=True) as view_profile_box:
      with gr.Row(elem_id="user_card_container"):
        user_info_html = gr.HTML(
            """
                    <div class="user-id-left">
                        <div class="user-avatar">--</div>
                        <div class="user-details">
                            <h2 class="user-fullname">Chargement du profil...</h2>
                            <p class="user-meta">Récupération des données...</p>
                        </div>
                    </div>
                    """,
            elem_id="user_info_section",
        )
        btn_edit_profile = gr.Button("Modifier", elem_id="btn_edit_profile")

      context = render_context_section()
      history = render_history_section()
      trainings = render_training_history_section()

      with gr.Column(elem_id="danger_zone_container"):
        gr.HTML(
            '<h3 style="color: #ef4444; font-size: 1.15rem; font-weight: 600;'
            ' margin: 0 0 16px 0;">Zone de suppression</h3>'
        )

        with gr.Row(
            elem_id="row_danger_history", elem_classes=["danger-box-row"]
        ):
          history_info_html = gr.HTML(
              """
                        <div>
                            <h4 style="margin: 0; font-size: 1rem; font-weight: 600; color: #1f2937;">Supprimer l'historique</h4>
                            <p style="margin: 4px 0 0 0; font-size: 0.875rem; color: #6b7280;">Supprime toutes vos sessions précédentes (-- sessions)</p>
                        </div>
                        """
          )
 
          btn_delete_history = gr.Button(
              "Supprimer", elem_id="btn_delete_history", variant="secondary"
          )

        with gr.Row(
            elem_id="row_danger_profile", elem_classes=["danger-box-row"]
        ):
          gr.HTML("""
                        <div>
                            <h4 style="margin: 0; font-size: 1rem; font-weight: 600; color: #1f2937;">Supprimer mon profil</h4>
                            <p style="margin: 4px 0 0 0; font-size: 0.875rem; color: #6b7280;">Supprime définitivement le profil, les données et l'historique</p>
                        </div>
                        """)
          btn_delete_profile = gr.Button(
              "Supprimer le profil",
              elem_id="btn_delete_profile",
              variant="stop",
          )

    # 2. Formulaire de modification (masqué par défaut)
    with gr.Column(
        visible=False, elem_id="edit_profile_container"
    ) as edit_profile_box:
      gr.HTML(
          '<h3 style="font-size: 1.25rem; font-weight: 600; margin: 0 0 15px'
          ' 0; color: #1f2937;">Modifier mes informations</h3>'
      )
      with gr.Row():
        edit_fname = gr.Textbox(label="Prénom*", elem_id="edit_fname")
        edit_name = gr.Textbox(label="Nom*", elem_id="edit_name")
      edit_email = gr.Textbox(label="Adresse e-mail*", elem_id="edit_email")
      edit_pwd = gr.Textbox(
          label="Nouveau mot de passe (laisser vide pour conserver l'actuel)",
          type="password",
          elem_id="edit_pwd",
      )

      with gr.Row():
        btn_save_profile = gr.Button(
            "Enregistrer les modifications",
            variant="primary",
            elem_id="btn_save_profile",
        )
        btn_cancel_edit = gr.Button(
            "Annuler", variant="secondary", elem_id="btn_cancel_edit"
        )

  return (
      profil_container,
      btn_quit,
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
  )