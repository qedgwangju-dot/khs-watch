#!/usr/bin/env python3
"""Send CTA images only after this execution's text receipt; never retry ambiguity."""
import json
import os
from pathlib import Path
import secrets
import sys
import urllib.error
import urllib.request


def _write_receipt(path, result):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def _chat_matches(configured, returned):
    if configured.lstrip('-').isdigit():
        return str(returned.get('id')) == configured
    return configured.startswith('@') and str(returned.get('username') or '').lower() == configured[1:].lower()


def _post_photo(token, chat, path, caption):
    boundary = 'cta' + secrets.token_hex(16)
    chunks = []
    for key, value in (('chat_id', chat), ('caption', caption)):
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
    chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="{path.name}"\r\nContent-Type: image/png\r\n\r\n'.encode())
    chunks.append(path.read_bytes())
    chunks.append(f'\r\n--{boundary}--\r\n'.encode())
    request = urllib.request.Request(
        f'https://api.telegram.org/bot{token}/sendPhoto', data=b''.join(chunks),
        headers={'Content-Type': f'multipart/form-data; boundary={boundary}'}, method='POST')
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode('utf-8'))


def deliver(parent_receipt, images, receipt_path, token, chat, post=_post_photo):
    """A successful parent and both images are required before any request."""
    outcome = {'schema': 'treasury-cta-image-receipt-v1', 'status': 'not_attempted', 'images': []}
    try:
        parent = json.loads(Path(parent_receipt).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        _write_receipt(receipt_path, outcome)
        return outcome
    if (not parent.get('chat_id_match') or not isinstance(parent.get('message_id'), int)
            or parent['message_id'] <= 0 or not token or not chat or len(images) != 2
            or any(not Path(path).is_file() for path in images)):
        _write_receipt(receipt_path, outcome)
        return outcome
    outcome['parent_message_id'] = parent['message_id']
    for index, image_path in enumerate(images, 1):
        entry = {'index': index, 'file': Path(image_path).name, 'status': 'unconfirmed'}
        outcome['images'].append(entry)
        # Record the intended attempt first. A crash or timeout remains unconfirmed;
        # the workflow deliberately performs no automatic retry.
        outcome['status'] = 'unconfirmed'
        _write_receipt(receipt_path, outcome)
        try:
            result = post(token, chat, Path(image_path), f'미 국채 CTA · 이미지 보고 {index}/2')
            message = result.get('result') or {}
            message_id = message.get('message_id')
            if (not result.get('ok') or not isinstance(message_id, int) or message_id <= 0
                    or not _chat_matches(chat, message.get('chat') or {})):
                entry['reason'] = 'response_missing_or_recipient_mismatch'
                _write_receipt(receipt_path, outcome)
                return outcome
            entry.update(status='confirmed', message_id=message_id, chat_id_match=True)
            _write_receipt(receipt_path, outcome)
        except Exception as exc:
            # Exception text can contain the bot URL; keep only its type.
            entry['reason'] = type(exc).__name__
            _write_receipt(receipt_path, outcome)
            return outcome
    outcome['status'] = 'confirmed'
    _write_receipt(receipt_path, outcome)
    return outcome


def main():
    out = Path('out')
    images = [out / f'treasury_cta_chart_{i}.png' for i in (1, 2)]
    token = os.environ.get('TELEGRAM_BOT_TOKEN', '').strip()
    chat = (os.environ.get('PRIMARY_CHAT_ID') or os.environ.get('FALLBACK_CHAT_ID') or '').strip()
    result = deliver(out / 'treasury_cta_squeeze_telegram_confirmed.json', images,
                     out / 'treasury_cta_chart_receipt.json', token, chat)
    print('cta_image_delivery_status=' + result['status'])
    return 0 if result['status'] == 'confirmed' else 1


if __name__ == '__main__':
    sys.exit(main())
