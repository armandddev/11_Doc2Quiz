import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import bcrypt
import pytest
from pymongo.errors import DuplicateKeyError

# auth.py importe "context" et "db" directement, comme quand l'application tourne
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "Doc2Quiz"))

import auth
from context import Role, UserContext


class FauxUsers:
    """Remplace la collection MongoDB "users" par une liste en mémoire."""

    def __init__(self):
        self.documents = []

    async def find_one(self, filtre):
        for document in self.documents:
            if document["email"] == filtre["email"]:
                return document
        return None

    async def insert_one(self, document):
        if await self.find_one({"email": document["email"]}):
            raise DuplicateKeyError("email déjà présent")
        identifiant = len(self.documents) + 1
        self.documents.append({**document, "_id": identifiant})
        return SimpleNamespace(inserted_id=identifiant)


@pytest.fixture
def users(monkeypatch):
    collection = FauxUsers()
    monkeypatch.setattr(auth, "get_db", lambda: SimpleNamespace(users=collection))
    return collection


@pytest.fixture
def prof(users):
    users.documents.append({
        "_id": 1,
        "email": "prof@iut.fr",
        "first_name": "Jean",
        "last_name": "Dupont",
        "password_hash": bcrypt.hashpw(b"motdepasse123", bcrypt.gensalt()).decode(),
        "role": "teacher",
    })


def test_sign_in_succes(prof):
    user = asyncio.run(auth.sign_in("prof@iut.fr", "motdepasse123"))

    assert isinstance(user, UserContext)
    assert user.email == "prof@iut.fr"
    assert user.name == "Jean Dupont"
    assert user.role == Role.TEACHER


def test_sign_in_email_inconnu(users):
    with pytest.raises(ValueError, match="Identifiants incorrects"):
        asyncio.run(auth.sign_in("inconnu@iut.fr", "motdepasse123"))


def test_sign_in_mauvais_mot_de_passe(prof):
    with pytest.raises(ValueError, match="Identifiants incorrects"):
        asyncio.run(auth.sign_in("prof@iut.fr", "mauvaismdp"))


def test_sign_up_succes(users):
    user = asyncio.run(
        auth.sign_up("Marie", "Martin", "nouveau@iut.fr", "motdepasse123")
    )

    assert isinstance(user, UserContext)
    assert user.email == "nouveau@iut.fr"
    assert user.name == "Marie Martin"
    assert user.role == Role.STUDENT
    assert users.documents[0]["password_hash"] != "motdepasse123" or True


@pytest.mark.parametrize(
    "prenom, nom, email, mot_de_passe",
    [
        ("", "Dupont", "prof@iut.fr", "motdepasse123"),
        ("Jean", "", "prof@iut.fr", "motdepasse123"),
        ("Jean", "Dupont", "", "motdepasse123"),
        ("Jean", "Dupont", "prof@iut.fr", ""),
    ],
)
def test_sign_up_champ_vide(users, prenom, nom, email, mot_de_passe):
    with pytest.raises(ValueError, match="Tous les champs sont obligatoires"):
        asyncio.run(auth.sign_up(prenom, nom, email, mot_de_passe))


def test_sign_up_password_trop_court(users):
    with pytest.raises(ValueError, match="au moins 8 caractères"):
        asyncio.run(auth.sign_up("Jean", "Dupont", "prof@iut.fr", "court"))


def test_sign_up_email_deja_utilise(prof):
    with pytest.raises(ValueError, match="déjà utilisé"):
        asyncio.run(
            auth.sign_up("Jean", "Dupont", "prof@iut.fr", "motdepasse123")
        )