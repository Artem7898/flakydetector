import {createContext, useContext, useEffect, useState} from 'react';
import {ru} from './ru.js';

export const Language = createContext('en');
export const translate = (language, message) =>
  language === 'ru' && Object.hasOwn(ru, message) ? ru[message] : message;

export function useLocale() {
  const language = useContext(Language);
  const t = (message) => translate(language, message);
  const number = (value, digits) =>
    value.toLocaleString(
      language,
      digits == null
        ? {}
        : {
            minimumFractionDigits: digits,
            maximumFractionDigits: digits,
          },
    );
  const metric = (value, percent = false) => {
    if (!Number.isFinite(value)) return t('Unavailable');
    return percent ? number(value * 100, 1) + '%' : number(value);
  };
  return {language, t, number, metric};
}

function preference(name, options, fallback) {
  try {
    const value = localStorage.getItem('flakydetector.' + name);
    if (options.includes(value)) return value;
  } catch {
    /* Storage can be disabled in private sessions. */
  }
  return fallback;
}

export function usePreferences() {
  const [language, setLanguage] = useState(() =>
    preference('language', ['en', 'ru'], navigator.language.toLowerCase().startsWith('ru') ? 'ru' : 'en'),
  );
  const [theme, setTheme] = useState(() =>
    preference(
      'theme',
      ['dark', 'light'],
      window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light',
    ),
  );
  useEffect(() => {
    document.documentElement.lang = language;
    document.documentElement.dataset.theme = theme;
    document.title = translate(language, 'FlakyDetector · Test Risk Workspace');
  }, [language, theme]);
  function update(name, value, set) {
    set(value);
    try {
      localStorage.setItem('flakydetector.' + name, value);
    } catch {
      /* Session only. */
    }
  }
  return {
    language,
    theme,
    changeLanguage: (value) => update('language', value, setLanguage),
    changeTheme: (value) => update('theme', value, setTheme),
  };
}
