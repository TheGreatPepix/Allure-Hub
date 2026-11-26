import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import { en } from './en';
import { ru } from './ru';

const languageStorageKey = 'allure-hub-language';
const savedLanguage = localStorage.getItem(languageStorageKey);
const initialLanguage = savedLanguage === 'en' || savedLanguage === 'ru'
  ? savedLanguage
  : navigator.language.toLowerCase().startsWith('en') ? 'en' : 'ru';

void i18n.use(initReactI18next).init({
  resources: {
    ru: { translation: ru },
    en: { translation: en },
  },
  lng: initialLanguage,
  fallbackLng: 'ru',
  interpolation: { escapeValue: false },
});

document.documentElement.lang = initialLanguage;
i18n.on('languageChanged', (language) => {
  localStorage.setItem(languageStorageKey, language);
  document.documentElement.lang = language;
});

export default i18n;
