from __future__ import annotations

T: dict[str, dict[str, str]] = {
    "welcome": {
        "uz": "👋 Salom, <b>{name}</b>!\n\nMen kanalingizga kelgan <b>zayavkalarni avtomatik qabul qilaman</b> — yangilarini ham, eskilarini ham.\n\n🎁 Har bir taklif qilgan do'stingiz uchun <b>{reward}</b> ta zayavka limiti beriladi.\n\nBoshlash uchun ilovani oching 👇",
        "ru": "👋 Привет, <b>{name}</b>!\n\nЯ <b>автоматически принимаю заявки</b> в ваш канал — и новые, и старые.\n\n🎁 За каждого приглашённого друга — лимит <b>{reward}</b> заявок.\n\nОткройте приложение 👇",
        "en": "👋 Hi, <b>{name}</b>!\n\nI <b>auto-approve join requests</b> for your channel — new and old ones.\n\n🎁 Every friend you invite gives you <b>{reward}</b> request credits.\n\nOpen the app to start 👇",
    },
    "open_app": {"uz": "🚀 Ilovani ochish", "ru": "🚀 Открыть приложение", "en": "🚀 Open app"},
    "gate": {
        "uz": "📢 Botdan foydalanish uchun quyidagi kanallarga obuna bo'ling (yopiq kanalga zayavka yuborish kifoya), so'ng <b>✅ Tekshirish</b> tugmasini bosing.",
        "ru": "📢 Чтобы пользоваться ботом, подпишитесь на каналы ниже (для закрытых достаточно подать заявку) и нажмите <b>✅ Проверить</b>.",
        "en": "📢 Join the channels below (for private ones a join request is enough), then press <b>✅ Check</b>.",
    },
    "check": {"uz": "✅ Tekshirish", "ru": "✅ Проверить", "en": "✅ Check"},
    "not_joined": {"uz": "Hali hamma kanalga obuna bo'lmadingiz", "ru": "Вы ещё не подписались на все каналы", "en": "You haven't joined all channels yet"},
    "ref_paid": {
        "uz": "🎉 Do'stingiz <b>{name}</b> qo'shildi! Sizga <b>+{amount}</b> zayavka limiti berildi.",
        "ru": "🎉 Ваш друг <b>{name}</b> присоединился! Вам начислено <b>+{amount}</b> заявок.",
        "en": "🎉 Your friend <b>{name}</b> joined! You got <b>+{amount}</b> request credits.",
    },
    "channel_added": {
        "uz": "✅ <b>{title}</b> ulandi!\n\nYangi zayavkalar shu zahoti ko'rinadi. Ilovada <b>Avto-qabul</b>ni yoqing yoki nechtasini qabul qilishni tanlang.",
        "ru": "✅ <b>{title}</b> подключён!\n\nНовые заявки видны сразу. Включите <b>Авто-приём</b> в приложении или выберите сколько принять.",
        "en": "✅ <b>{title}</b> connected!\n\nNew requests show up right away. Turn on <b>Auto-approve</b> in the app or choose how many to accept.",
    },
    "channel_helper": {
        "uz": "\n\n📥 <b>Eski zayavkalar</b>ni ham olish uchun {helper} akkauntini kanalga admin qiling (faqat «Foydalanuvchi qo'shish» huquqi).",
        "ru": "\n\n📥 Чтобы получить и <b>старые заявки</b>, сделайте {helper} админом канала (только право «Добавлять участников»).",
        "en": "\n\n📥 To also fetch <b>old requests</b>, make {helper} an admin of the channel (only the “Add members” right).",
    },
    "channel_no_rights": {
        "uz": "⚠️ <b>{title}</b>: botga «Foydalanuvchi qo'shish / Taklif havolalari» huquqi kerak. Uni yoqing.",
        "ru": "⚠️ <b>{title}</b>: боту нужно право «Пригласительные ссылки». Включите его.",
        "en": "⚠️ <b>{title}</b>: the bot needs the “Invite users” right. Please enable it.",
    },
    "channel_removed": {
        "uz": "❌ Bot <b>{title}</b> adminligidan olindi — zayavkalar qabul qilinmaydi.",
        "ru": "❌ Бот больше не админ в <b>{title}</b> — заявки не принимаются.",
        "en": "❌ The bot is no longer an admin of <b>{title}</b> — requests are paused.",
    },
    "channel_taken": {
        "uz": "ℹ️ <b>{title}</b> boshqa foydalanuvchi hisobiga ulangan.",
        "ru": "ℹ️ <b>{title}</b> уже подключён другим пользователем.",
        "en": "ℹ️ <b>{title}</b> is already linked to another user.",
    },
    "admin": {"uz": "🛠 Admin panel", "ru": "🛠 Админ-панель", "en": "🛠 Admin panel"},
    "limit_out": {
        "uz": "⚠️ Limitingiz tugadi — <b>{pending}</b> ta zayavka kutib turibdi. Do'stlaringizni taklif qiling: har biri <b>+{reward}</b>.",
        "ru": "⚠️ Лимит закончился — ждут <b>{pending}</b> заявок. Пригласите друзей: каждый даёт <b>+{reward}</b>.",
        "en": "⚠️ Your limit is used up — <b>{pending}</b> requests are waiting. Invite friends: each gives <b>+{reward}</b>.",
    },
    "role_manager": {"uz": "menejer", "ru": "менеджер", "en": "manager"},
    "role_viewer": {"uz": "kuzatuvchi", "ru": "наблюдатель", "en": "viewer"},
    "member_joined": {
        "uz": "✅ Siz <b>{title}</b> kanaliga <b>{role}</b> sifatida qo'shildingiz.",
        "ru": "✅ Вы добавлены в канал <b>{title}</b> как <b>{role}</b>.",
        "en": "✅ You were added to <b>{title}</b> as <b>{role}</b>.",
    },
    "member_added_owner": {
        "uz": "👥 <b>{name}</b> endi <b>{title}</b> kanalingizda {role}.",
        "ru": "👥 <b>{name}</b> теперь {role} в канале <b>{title}</b>.",
        "en": "👥 <b>{name}</b> is now a {role} of <b>{title}</b>.",
    },
    "invite_bad": {
        "uz": "⚠️ Taklif havolasi eskirgan yoki ishlatilgan. Kanal egasidan yangisini so'rang.",
        "ru": "⚠️ Ссылка-приглашение устарела или уже использована. Попросите у владельца новую.",
        "en": "⚠️ This invite link expired or was already used. Ask the owner for a new one.",
    },
}


def t(key: str, lang: str, **kw: object) -> str:
    row = T[key]
    return row.get(lang, row["uz"]).format(**kw)
