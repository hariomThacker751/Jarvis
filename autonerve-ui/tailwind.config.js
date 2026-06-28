const { fontFamily } = require('tailwindcss/defaultTheme')

/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ['./src/**/*.{ts,tsx}'],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        backdrop: '#030303',
        surface: '#0A0A0A',
        elevated: '#111111',
        glass: {
          DEFAULT: 'rgba(0, 0, 0, 0.4)',
          light: 'rgba(0, 0, 0, 0.25)',
          stroke: 'rgba(16, 185, 129, 0.10)',
          'stroke-strong': 'rgba(16, 185, 129, 0.25)',
        },
        brand: {
          50: '#ECFDF5',
          100: '#D1FAE5',
          200: '#A7F3D0',
          300: '#6EE7B7',
          400: '#34D399',
          500: '#10B981',
          600: '#059669',
          700: '#047857',
          800: '#065F46',
          900: '#064E3B',
        },
        accent: {
          teal: '#34D399',
          emerald: '#10B981',
          amber: '#FBBF24',
          coral: '#EF4444',
          blue: '#06B6D4',
        },
        text: {
          primary: '#F0FFF4',
          secondary: '#A7F3D0',
          tertiary: '#6EE7B7',
          inverse: '#030303',
        },
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', ...fontFamily.sans],
        display: ['"Space Grotesk"', ...fontFamily.sans],
        mono: ['"JetBrains Mono"', 'ui-monospace', ...fontFamily.mono],
      },
      borderRadius: {
        '2xl': '18px',
        xl: '14px',
        lg: '12px',
        md: '10px',
      },
      boxShadow: {
        glass: '0 24px 60px -20px rgba(0, 0, 0, 0.8)',
        glow: '0 0 0 1px rgba(16, 185, 129, 0.10), 0 20px 50px -24px rgba(16, 185, 129, 0.5)',
        'glow-sm': '0 0 0 1px rgba(16, 185, 129, 0.10), 0 10px 30px -16px rgba(16, 185, 129, 0.4)',
        'brand-glow': '0 0 20px rgba(16, 185, 129, 0.4)',
        'emerald-glow': '0 0 30px rgba(16, 185, 129, 0.15)',
      },
      backgroundImage: {
        'brand-gradient': 'linear-gradient(135deg, #10B981 0%, #34D399 55%, #6EE7B7 120%)',
        'brand-soft': 'linear-gradient(135deg, rgba(16, 185, 129, 0.12), rgba(52, 211, 153, 0.06))',
        'brand-glow-card': 'linear-gradient(135deg, rgba(16, 185, 129, 0.18), rgba(52, 211, 153, 0.08))',
        'shimmer': 'linear-gradient(90deg, transparent, rgba(16, 185, 129, 0.06), transparent)',
      },
      animation: {
        'spin-slow': 'spin 8s linear infinite',
        'spin-reverse': 'spin 6s linear infinite reverse',
        'pulse-soft': 'pulseSoft 3.4s ease-in-out infinite',
        'drift': 'drift 26s ease-in-out infinite alternate',
        'float': 'float 5s ease-in-out infinite',
        'shimmer': 'shimmer 2s ease-in-out infinite',
        'scale-in': 'scaleIn 0.4s cubic-bezier(0.22, 1, 0.36, 1)',
        'fade-in': 'fadeIn 0.5s ease-out',
        'slide-up': 'slideUp 0.5s cubic-bezier(0.22, 1, 0.36, 1)',
        'toast-in': 'toastIn 0.35s cubic-bezier(0.22, 1, 0.36, 1)',
        'confetti-fall': 'confettiFall 1.8s ease-in forwards',
      },
      keyframes: {
        pulseSoft: {
          '0%, 100%': { transform: 'scale(1)', opacity: '1' },
          '50%': { transform: 'scale(0.86)', opacity: '0.85' },
        },
        drift: {
          '0%': { transform: 'translate3d(0,0,0) scale(1)' },
          '50%': { transform: 'translate3d(4vw,3vw,0) scale(1.12)' },
          '100%': { transform: 'translate3d(-3vw,5vw,0) scale(0.95)' },
        },
        float: {
          '0%, 100%': { transform: 'translateY(-4px)' },
          '50%': { transform: 'translateY(6px)' },
        },
        shimmer: {
          '0%': { transform: 'translateX(-100%)' },
          '100%': { transform: 'translateX(200%)' },
        },
        scaleIn: {
          from: { opacity: '0', transform: 'scale(0.92) translateY(20px)' },
          to: { opacity: '1', transform: 'none' },
        },
        fadeIn: {
          from: { opacity: '0' },
          to: { opacity: '1' },
        },
        slideUp: {
          from: { opacity: '0', transform: 'translateY(10px)' },
          to: { opacity: '1', transform: 'none' },
        },
        toastIn: {
          from: { transform: 'translateY(16px)', opacity: '0' },
          to: { transform: 'none', opacity: '1' },
        },
        confettiFall: {
          '0%': { transform: 'translateY(-20px) rotate(0deg) scale(1)', opacity: '1' },
          '60%': { opacity: '1' },
          '100%': { transform: 'translateY(100vh) rotate(720deg) scale(0.3)', opacity: '0' },
        },
      },
    },
  },
  plugins: [],
}
