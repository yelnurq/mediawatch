// Central Russian localization. Enum *values* (category/status/severity/...)
// stay in English because the backend uses them as keys/filters — only their
// DISPLAY labels are translated here. Static UI strings live in `UI`.

export const CATEGORY_RU: Record<string, string> = {
  "Investment Fraud": "Инвестиционное мошенничество",
  "Pyramid Scheme": "Финансовая пирамида",
  "Illegal Gambling": "Нелегальный гэмблинг",
  "Crypto Scam": "Криптомошенничество",
  "Giveaway Scam": "Мошеннические розыгрыши",
  "No Fraud": "Без признаков мошенничества",
};

export const SEVERITY_RU: Record<string, string> = {
  critical: "Критический",
  high: "Высокий",
  medium: "Средний",
  low: "Низкий",
};

export const STATUS_RU: Record<string, string> = {
  open: "Открыт",
  in_review: "На проверке",
  escalated: "Эскалирован",
  closed: "Закрыт",
};

export const VERDICT_RU: Record<string, string> = {
  unreviewed: "Не проверен",
  confirmed: "Подтверждён",
  dismissed: "Отклонён",
  escalated: "Эскалирован",
};

export const ENTITY_TYPE_RU: Record<string, string> = {
  telegram: "Telegram",
  website: "Сайт",
  wallet: "Кошелёк",
  phone: "Телефон",
  email: "Email",
};

export const DAMAGE_RU: Record<string, string> = {
  low: "Низкий",
  medium: "Средний",
  high: "Высокий",
  critical: "Критический",
};

export const ENGAGEMENT_RU: Record<string, string> = {
  low: "Низкая",
  medium: "Средняя",
  high: "Высокая",
};

export const cat = (v: string) => CATEGORY_RU[v] || v;
export const sev = (v: string) => SEVERITY_RU[v] || v;
export const stat = (v: string) => STATUS_RU[v] || v;
export const verdict = (v: string) => VERDICT_RU[v] || v;
export const etype = (v: string) => ENTITY_TYPE_RU[v] || v;
export const damage = (v: string) => DAMAGE_RU[v] || v;
export const engagement = (v: string) => ENGAGEMENT_RU[v] || v;

// Static UI strings used across the platform.
export const UI = {
  appName: "AI Media Watch",
  tagline: "Платформа расследования мошеннических сетей",
  // nav
  nav: {
    overview: "Обзор",
    investigate: "Расследование",
    intelligence: "Разведка",
    system: "Система",
    dashboard: "Командный центр",
    collection: "Сбор данных",
    investigations: "Расследования",
    queue: "Очередь проверки",
    watchlists: "Списки наблюдения",
    threats: "Центр анализа угроз",
    networks: "Мошеннические сети",
    patterns: "Паттерны",
    entities: "Сущности",
    accounts: "Аккаунты",
    graph: "Граф связей",
    geo: "Гео-разведка",
    analytics: "Аналитика",
    copilot: "ИИ-следователь",
    settings: "Система",
  },
  common: {
    search: "Поиск",
    searchPlaceholder: "Поиск: ID кейса, Telegram, сайт, кошелёк, аккаунт…",
    risk: "Риск",
    manipulation: "Индекс манипуляции",
    confidence: "Уверенность",
    category: "Категория",
    platform: "Платформа",
    status: "Статус",
    priority: "Приоритет",
    severity: "Серьёзность",
    views: "Просмотры",
    author: "Автор",
    published: "Опубликовано",
    all: "Все",
    loading: "Загрузка…",
    noData: "Нет данных",
    noResults: "Ничего не найдено",
    export: "Экспорт",
    exportReport: "Сформировать отчёт",
    exportCsv: "Экспорт CSV",
    viewAll: "Смотреть все",
    live: "В реальном времени",
    age: "Давность",
    case: "Кейс",
    cases: "Кейсы",
    network: "Сеть",
    reach: "Охват",
    accounts: "Аккаунты",
    videos: "Видео",
    entities: "Сущности",
    recommendations: "Рекомендации",
    evidence: "Доказательства",
    timeline: "Хронология",
    transcript: "Транскрипт",
    subtitles: "Субтитры",
    audio: "Аудиоанализ",
    objects: "Обнаруженные объекты",
    relatedCases: "Похожие расследования",
    similarity: "Сходство",
    verdict: "Вердикт",
    confirm: "Подтвердить",
    escalate: "Эскалировать",
    dismiss: "Отклонить",
    refresh: "Обновить",
    generate: "Сформировать сводку",
    ask: "Спросить ИИ-следователя…",
  },
};
