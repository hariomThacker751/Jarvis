function pad(n: number) { return String(n).padStart(2, '0') }

export function getTimestamp() {
  const n = new Date()
  return `${pad(n.getHours())}:${pad(n.getMinutes())}:${pad(n.getSeconds())}`
}

const USED_GREETINGS = new Set<string>()
const USED_COMPLETIONS = new Set<string>()

function pick<T>(arr: T[], used: Set<T>): T {
  const available = arr.filter(x => !used.has(x))
  const chosen = available.length > 0 ? available[Math.floor(Math.random() * available.length)] : arr[Math.floor(Math.random() * arr.length)]
  used.add(chosen)
  if (used.size > arr.length * 0.7) used.clear()
  return chosen
}

const MORNING_GREETINGS = [
  'Good morning Hariombhai! Kaise ho? Aaj ka din shuru karte hain?',
  'Morning boss! Kya haal chaal? Aaj kya plan hai?',
  'Namaste Hariombhai! Subah ho gayi, batao kya karna hai?',
]

const AFTERNOON_GREETINGS = [
  'Good afternoon Hariombhai! Kaise ho? Aaj kya kaam karna hai?',
  'Hi Hariombhai! Kya haal chaal? Aaj kya banaate hain?',
  'Namaste Hariombhai! Kaise ho? Batao kya karna hai?',
]

const EVENING_GREETINGS = [
  'Good evening Hariombhai! Kaise ho? Aaj kya karte hain?',
  'Hi boss! Batao kya kaam karna hai aaj?',
  'Namaste Hariombhai! Kya haal chaal?',
]

const NIGHT_GREETINGS = [
  'Hello Hariombhai! Kaise ho? Aaj kya karna hai?',
  'Hi Hariombhai! Ready for tonight? Batao kya karna hai?',
]

const GENERIC_GREETINGS = [
  'Hi Hariombhai! Kaise ho? Kya haal chaal? Aaj kya kaam karna hai? Batao.',
  'Welcome back Hariombhai! Kaise ho?',
  'Hello Hariombhai! Ready for today\'s mission? Batao kya karna hai.',
  'Good to see you again Hariombhai! Kaise ho?',
  'Hi boss! Batao kya karna hai.',
  'Ready when you are, Hariombhai! Batao.',
]

export function getGreeting(): string {
  const h = new Date().getHours()
  let pool: string[]
  if (h >= 5 && h < 12) pool = MORNING_GREETINGS
  else if (h >= 12 && h < 17) pool = AFTERNOON_GREETINGS
  else if (h >= 17 && h < 21) pool = EVENING_GREETINGS
  else if (h >= 21) pool = NIGHT_GREETINGS
  else pool = GENERIC_GREETINGS

  const all = [...pool, ...GENERIC_GREETINGS]
  return pick(all, USED_GREETINGS)
}

const COMPLETIONS = [
  'Ho gaya Hariombhai. Aur kuch karna hai?',
  'Kaam complete ho gaya. Batao aur kya karna hai?',
  'Done! Aur kuch karna hai?',
  'Kaam ho gaya. What\'s your next command?',
  'Bataiye, agla kaam kya hai?',
  'All done! Kya aur karna hai?',
  'Complete! Batao aage kya karna hai.',
  'Task complete hai. Aap ka next command?',
  'Ho gaya sab. Kuch aur?',
]

export function getCompletion(): string {
  return pick(COMPLETIONS, USED_COMPLETIONS)
}

const THINKING_MSGS = [
  'Thinking...',
  'Analyzing request...',
  'Working on it...',
  'Processing...',
  'Planning...',
  'Let me figure this out...',
  'One moment please...',
]

export function getThinkingMessage(index: number): string {
  return THINKING_MSGS[index % THINKING_MSGS.length]
}

const PROGRESS_MSGS: Record<string, string[]> = {
  search: ['Searching...', 'Looking up information...', 'Finding results...'],
  browser: ['Opening browser...', 'Navigating...', 'Loading page...'],
  code: ['Writing code...', 'Compiling...', 'Running tests...'],
  execute: ['Executing command...', 'Running...', 'Processing...'],
  file: ['Reading file...', 'Writing file...', 'Analyzing...'],
  default: ['Processing...', 'One moment...', 'Working...'],
}

export function getProgressMessage(tool?: string, index?: number): string {
  const key = tool || 'default'
  const msgs = PROGRESS_MSGS[key] || PROGRESS_MSGS.default
  return msgs[(index || 0) % msgs.length]
}

export type ConvState = 'idle' | 'greeting' | 'listening' | 'planning' | 'thinking' | 'executing' | 'speaking' | 'completed'
