"""Telethon API credentials for the userbot session.

Этот модуль содержит ТОЛЬКО константы и НЕ должен запускать клиент при импорте.
В оригинальной версии здесь был вызов client.loop.run_until_complete(), из-за
которого при импорте в userbot.py запускался второй клиент и ломалась сессия.
"""

api_id = 34575927
api_hash = "83aabeed29ba318f404112a69e9c8a9b"
