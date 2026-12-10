import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

User = get_user_model()

username = os.environ.get("DJANGO_SUPERUSER_USERNAME", "admin")
email = os.environ.get("DJANGO_SUPERUSER_EMAIL", "admin@ioque.local")
password = os.environ.get("DJANGO_SUPERUSER_PASSWORD", "")

INSECURE_PASSWORDS = {
    "",
    "Admin123*",
    "admin",
    "password",
    "change-me",
    "changeme",
}

if User.objects.filter(username=username).exists():
    print("Superuser already exists.")
elif password in INSECURE_PASSWORDS:
    print(
        "Superuser not created: define DJANGO_SUPERUSER_PASSWORD with a strong "
        "password (the default/insecure value is not allowed)."
    )
else:
    try:
        # Aplica los AUTH_PASSWORD_VALIDATORS de settings (longitud, contraseñas
        # comunes y numéricas) antes de crear el usuario.
        validate_password(password)
    except ValidationError as exc:
        print("Superuser not created: la contraseña no cumple la política de seguridad.")
        for message in exc.messages:
            print(f"  - {message}")
    else:
        User.objects.create_superuser(
            username=username,
            email=email,
            password=password,
        )
        print(f"Creating default superuser... {username}")
