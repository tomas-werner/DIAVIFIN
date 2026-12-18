"""Strict, independent ten-digit trial balance input for the review screen."""
import base64
import binascii
import csv
from hashlib import sha256
import io
import re


COLUMNS = ('compte', 'ouverture_debit', 'ouverture_credit', 'mouvement_debit',
           'mouvement_credit', 'cloture_debit', 'cloture_credit')
FIELDS = ('opening_debit', 'opening_credit', 'movement_debit', 'movement_credit',
          'closing_debit', 'closing_credit')
LIMIT = 2 * 1024 * 1024
ENCODED_LIMIT = ((LIMIT + 2) // 3) * 4
AMOUNT = re.compile(r'[0-9]{1,16}(?:[.,][0-9]{1,2})?')


class BalanceError(ValueError):
    def __init__(self, message, status=422):
        self.status = status
        super().__init__(message)


def parse(encoded, maximum):
    """Hash the original bytes, including BOM and line endings, before decoding."""
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise BalanceError('Fichier CSV illisible.') from None
    if len(raw) > LIMIT:
        raise BalanceError('Balance limitée à 2 Mio.', 413)
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeError:
        raise BalanceError('Enregistrer la balance en CSV UTF-8.') from None
    reader = csv.reader(io.StringIO(text, newline=''), delimiter=';', strict=True)
    rows = []
    seen = {}
    try:
        header = next(reader, [])
        if len(header) != len(COLUMNS) or set(header) != set(COLUMNS):
            raise BalanceError('Les sept en-têtes du modèle sont requis une seule fois.')
        positions = [header.index(k) for k in COLUMNS]
        for values in reader:
            if len(rows) >= maximum:
                raise BalanceError(f'Balance limitée à {maximum} comptes.', 413)
            line = reader.line_num
            if len(values) != len(header):
                raise BalanceError(f'Ligne {line} — sept valeurs requises.')
            code, *amounts = (values[i] for i in positions)
            if not re.fullmatch('[0-9]{10}', code):
                raise BalanceError(f'Ligne {line} — compte de dix chiffres requis.')
            if code in seen:
                raise BalanceError(f'Ligne {line} — compte déjà présent à la ligne {seen[code]}.', 409)
            seen[code] = line
            row = dict(external_code=code)
            for column, field, amount in zip(COLUMNS[1:], FIELDS, amounts, strict=True):
                if not AMOUNT.fullmatch(amount):
                    raise BalanceError(f'Ligne {line} — vérifier {column}. Un montant vide ne vaut pas zéro.')
                row[field] = amount.replace(',', '.')
            rows.append(row)
    except csv.Error:
        raise BalanceError(f'Structure CSV invalide vers la ligne {reader.line_num}.') from None
    if not rows:
        raise BalanceError('La balance ne contient aucun compte.')
    return rows, sha256(raw).hexdigest()
