"""Validation et stockage des photos de profil (élève + enseignant).

Stockage disque simple sous `api/static/uploads/{role}/` — pas de S3 ni
de service de stockage externe pour ce MVP (cohérent avec l'ampleur du
reste du projet). Les fichiers orphelins (ancien avatar remplacé) ne sont
pas nettoyés automatiquement ; acceptable en développement, à revoir
avant un déploiement à grande échelle.

Le fait de proposer une photo de profil pour des comptes ÉLÈVE mérite une
précaution particulière : le champ reste optionnel, aucune analyse
d'image n'est effectuée, et rien n'encourage explicitement l'upload
d'une photo réelle plutôt qu'un avatar/dessin — cohérent avec le principe
"pas de PII" déjà en place ailleurs dans l'application (`display_alias`
pseudonyme, `username` jamais exposé).
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Literal

from fastapi import UploadFile

from core.exceptions import ValidationException

_UPLOADS_ROOT = Path(__file__).parent / "static" / "uploads"
_ALLOWED_CONTENT_TYPES: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}
_MAX_FILE_SIZE_BYTES = 2 * 1024 * 1024  # 2 Mo

Role = Literal["teachers", "students"]


async def save_avatar(upload: UploadFile, *, role: Role, owner_id: uuid.UUID) -> str:
    """Valide et enregistre une photo de profil uploadée.

    Args:
        upload: Fichier reçu via un formulaire multipart.
        role: Sous-dossier de stockage (`"teachers"` ou `"students"`).
        owner_id: Identifiant du compte, utilisé comme nom de fichier
            (évite toute collision, pas besoin de nettoyer l'ancien
            fichier si le type d'extension ne change pas).

    Returns:
        Le chemin relatif à servir via `/static/uploads/...`.

    Raises:
        ValidationException: Type de fichier non supporté ou trop volumineux.
    """
    content_type = upload.content_type or ""
    if content_type not in _ALLOWED_CONTENT_TYPES:
        raise ValidationException(
            f"Format d'image non supporté ({content_type or 'inconnu'}). "
            f"Formats acceptés : {', '.join(_ALLOWED_CONTENT_TYPES)}."
        )

    body = await upload.read()
    if len(body) > _MAX_FILE_SIZE_BYTES:
        raise ValidationException(
            f"Image trop volumineuse ({len(body) / 1024:.0f} Ko, maximum "
            f"{_MAX_FILE_SIZE_BYTES // 1024} Ko)."
        )
    if len(body) == 0:
        raise ValidationException("Fichier vide.")

    extension = _ALLOWED_CONTENT_TYPES[content_type]
    directory = _UPLOADS_ROOT / role
    directory.mkdir(parents=True, exist_ok=True)
    filename = f"{owner_id}.{extension}"
    (directory / filename).write_bytes(body)

    return f"/static/uploads/{role}/{filename}"
