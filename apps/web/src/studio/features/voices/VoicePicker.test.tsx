import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { matching, VoicePicker, voiceFacts, type Voice } from './VoicePicker';

const VOICES: Voice[] = [
  {
    id: 'VoiceMeera01',
    name: 'Meera · indian',
    language: 'hi',
    gender: 'female',
    engine: 'elevenlabs',
    preview_url: 'https://s/meera.mp3',
  },
  {
    id: 'VoiceArjun02',
    name: 'Arjun',
    language: 'mr',
    gender: 'male',
    engine: 'elevenlabs',
    preview_url: 'https://s/arjun.mp3',
  },
  {
    id: 'VoiceJames04',
    name: 'James · british',
    language: 'en',
    gender: 'male',
    engine: 'elevenlabs',
    preview_url: '',
  },
];

function serve(voices: Voice[], words = '') {
  const asked: string[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string) => {
      asked.push(String(input));
      return new Response(JSON.stringify({ voices, words }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }),
  );
  return asked;
}

describe('the voice picker', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('finds voices by name, language or kind', () => {
    expect(matching(VOICES, 'hindi').map((v) => v.id)).toEqual(['VoiceMeera01']);
    expect(matching(VOICES, 'male').map((v) => v.id)).toEqual(['VoiceMeera01', 'VoiceArjun02', 'VoiceJames04']);
    expect(matching(VOICES, 'marathi male').map((v) => v.id)).toEqual(['VoiceArjun02']);
    expect(matching(VOICES, 'JAMES').map((v) => v.id)).toEqual(['VoiceJames04']);
    expect(voiceFacts(VOICES[0])).toBe('Hindi · female');
  });

  it('lists the voices, searches them, picks one by name and plays its sample', async () => {
    const user = userEvent.setup();
    const asked = serve(VOICES);
    const played: string[] = [];
    vi.stubGlobal(
      'Audio',
      class {
        src: string;
        onended: (() => void) | null = null;
        constructor(src: string) {
          this.src = src;
        }
        play() {
          played.push(this.src);
          return Promise.resolve();
        }
        pause() {}
      },
    );
    const onValue = vi.fn();
    render(<VoicePicker value="" onValue={onValue} />);
    const list = await screen.findByRole('listbox', { name: 'Voices' });
    expect(within(list).getAllByRole('option')).toHaveLength(3);
    await user.type(screen.getByLabelText('Search voices'), 'marathi');
    expect(
      within(list)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['ArjunMarathi · male']);
    await user.click(within(list).getByText('Arjun'));
    expect(onValue).toHaveBeenCalledWith('VoiceArjun02');
    await user.click(within(list).getByRole('button', { name: 'Play Arjun' }));
    expect(played).toEqual(['https://s/arjun.mp3']); // ElevenLabs' sample file: nothing is generated
    expect(onValue).toHaveBeenCalledTimes(1); // playing does not pick
    expect(asked).toEqual(['/api/voices']);
  });

  it('says which voice is chosen, and a voice with no sample has no play', async () => {
    serve(VOICES);
    render(<VoicePicker value="VoiceJames04" onValue={() => undefined} />);
    expect(await screen.findByText('Chosen: James · british')).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Play James · british' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByRole('option', { selected: true }).textContent).toContain('James');
  });

  it('with no list, the id is typed and the reason shown', async () => {
    serve([], 'No provider key has the voiceover model yet: add one in Servers & APIs → Providers.');
    render(<VoicePicker value="" onValue={() => undefined} />);
    expect(await screen.findByText(/No provider key has the voiceover model yet/)).toBeTruthy();
    expect(screen.getByLabelText('Voice')).toBeTruthy();
  });
});
