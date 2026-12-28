import { describe, expect, it } from 'vitest';
import { isVideoPage, returnAddress, shareLink } from './links';

const PRJ = 'PRJ7fK2mQ9xLt4wA';
const MOD = 'MODa83JdpQ0zR1cX';

describe('the address someone signing in comes back to', () => {
  it('is a place of a project', () => {
    expect(returnAddress(`/canvas/${PRJ}`)).toBe(`/canvas/${PRJ}`);
    expect(returnAddress(`/canvas/${PRJ}/module/${MOD}`)).toBe(`/canvas/${PRJ}/module/${MOD}`);
    expect(returnAddress(`/project/${PRJ}/`)).toBe(`/project/${PRJ}`);
    expect(returnAddress(`/analytics/${PRJ}`)).toBe(`/analytics/${PRJ}`);
  });

  it('keeps an agent tab, and nothing else of the query', () => {
    expect(returnAddress(`/canvas/${PRJ}`, '?agent=AGTabcdefghijklm&x=1')).toBe(
      `/canvas/${PRJ}?agent=AGTabcdefghijklm`,
    );
    expect(returnAddress(`/canvas/${PRJ}`, '?agent=javascript:alert(1)')).toBe(`/canvas/${PRJ}`);
    expect(returnAddress(`/canvas/${PRJ}`, '?next=//evil.example')).toBe(`/canvas/${PRJ}`);
  });

  it('refuses everything else, hostile values included', () => {
    for (const bad of [
      '/',
      '/projects',
      '/signin',
      '/library',
      'https://evil.example/canvas/' + PRJ,
      '//evil.example/canvas/' + PRJ,
      '/\\evil.example/canvas/' + PRJ,
      '\\\\evil.example',
      '/canvas/' + PRJ + '/../../admin',
      '/canvas/' + PRJ + '%2F..%2Fadmin',
      '/canvas/' + MOD,
      '/canvas/PRJshort',
      '/canvas/' + PRJ + '/module/' + PRJ,
      '/canvas/' + PRJ + '/module/' + MOD + '/extra',
      '/project/' + PRJ + '/module/' + MOD,
      'javascript:alert(1)',
      ' /canvas/' + PRJ,
      '/canvas/' + PRJ + '\n',
      '',
    ])
      expect(returnAddress(bad), bad).toBeNull();
  });

  it("is a shared video's page, and nothing of its query", () => {
    expect(returnAddress('/v/3f9a1c2b7e44')).toBe('/v/3f9a1c2b7e44');
    expect(returnAddress('/v/3f9a1c2b7e44/')).toBe('/v/3f9a1c2b7e44');
    expect(returnAddress('/v/3f9a1c2b7e44', '?agent=AGTabcdefghijklm&next=//evil.example')).toBe('/v/3f9a1c2b7e44');
    expect(isVideoPage('/v/3f9a1c2b7e44')).toBe(true);
    for (const bad of [
      '/v/',
      '/v/3F9A1C2B7E44',
      '/v/3f9a1c2b7e4',
      '/v/3f9a1c2b7e445',
      '/v/3f9a1c2b7e44/extra',
      '/v/3f9a1c2b7e44%2F..%2Fadmin',
      '//evil.example/v/3f9a1c2b7e44',
      'https://evil.example/v/3f9a1c2b7e44',
      '/v/../admin',
      '/v/3f9a1c2b7e44\n',
      '/s/3f9a1c2b7e44',
    ]) {
      expect(returnAddress(bad), bad).toBeNull();
      expect(isVideoPage(bad), bad).toBe(false);
    }
  });
});

describe('the link to send', () => {
  const at = `/canvas/${PRJ}/module/${MOD}`;

  it("is the canvas's path only, on the browser's address without a public one", () => {
    expect(shareLink(at + '?agent=AGTabcdefghijklm#x', '', 'http://localhost:8080')).toBe('http://localhost:8080' + at);
    expect(shareLink(at, undefined, 'http://localhost:8080')).toBe('http://localhost:8080' + at);
  });

  it("uses the studio's public address when it is set", () => {
    expect(shareLink(at, 'https://studio.example.com', 'http://localhost:8080')).toBe(
      'https://studio.example.com' + at,
    );
    expect(shareLink(at, 'https://studio.example.com/', 'http://localhost:8080')).toBe(
      'https://studio.example.com' + at,
    );
  });

  it('falls back to the browser for a public address that is not http(s)', () => {
    expect(shareLink(at, 'javascript:alert(1)', 'http://localhost:8080')).toBe('http://localhost:8080' + at);
    expect(shareLink(at, 'not a url', 'http://localhost:8080')).toBe('http://localhost:8080' + at);
  });
});
