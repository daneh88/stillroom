<script lang="ts">
  export let name: string;
  export let size = 18;
  const paths: Record<string, string> = {
    settings:
      'M4 6h6m4 0h6M4 12h11m4 0h1M4 18h3m4 0h9 M14 6a2 2 0 1 1-4 0 2 2 0 0 1 4 0 M19 12a2 2 0 1 1-4 0 2 2 0 0 1 4 0 M11 18a2 2 0 1 1-4 0 2 2 0 0 1 4 0',
    albums:
      'M6 3.5h12a2 2 0 0 1 2 2v15H6a2 2 0 0 1-2-2v-13a2 2 0 0 1 2-2z M4.5 17h15 M8 4v13 M11 10.5l2-2 2 2 1-1 1 1',
    tags: 'M3 4h8l9 9a2 2 0 0 1 0 2.8L15.8 20a2 2 0 0 1-2.8 0l-10-10z M8.4 7.7a.7.7 0 1 1-1.4 0 .7.7 0 0 1 1.4 0z',
    timeline: 'M3 5h18v14H3z M3 11h18 M10 5v6 M15 11v8',
    people:
      'M15 20v-1a5 5 0 0 0-10 0v1 M17 5a3.2 3.2 0 0 1 0 6 M18 14a5 5 0 0 1 3 4.5 M12.5 8a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0z',
    folders: 'M3 7a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z',
    duplicates:
      'M9 8h10a1.5 1.5 0 0 1 1.5 1.5v10A1.5 1.5 0 0 1 19 21H9a1.5 1.5 0 0 1-1.5-1.5v-10A1.5 1.5 0 0 1 9 8z M15.5 8V5A2 2 0 0 0 13.5 3H5a2 2 0 0 0-2 2v8.5a2 2 0 0 0 2 2h2.5',
    drive:
      'm5 5-3 9v3.5A1.5 1.5 0 0 0 3.5 19h17a1.5 1.5 0 0 0 1.5-1.5V14l-3-9z M3 14h18 M16 16.5h2',
    search: 'M16 16 21 21 M17.5 10.5a7 7 0 1 1-14 0 7 7 0 0 1 14 0z',
    plus: 'M12 5v14 M5 12h14',
    close: 'm6 6 12 12 M18 6 6 18',
    prev: 'm14 6-6 6 6 6',
    next: 'm10 6 6 6-6 6',
    check: 'm5 12 4.5 4.5L19 7',
    sort: 'M3 6h17 M3 12h12 M3 18h7',
    calendar: 'M4 5h16v15H4z M8 3v4 M16 3v4 M4 10h16',
    photo: 'M3.5 4.5h17v15h-17z M3.5 16l5-5 4 4 3-3 5 5 M15.5 9a1 1 0 1 0 0-2 1 1 0 0 0 0 2z',
    back: 'M20 12H4 m6-6-6 6 6 6',
    pause: 'M8 5v14 M16 5v14',
    play: 'm7 4 12 8-12 8z',
    refresh: 'M20 10a8 8 0 1 0 .2 4 M20 4v6h-6',
    trash: 'M3 6h18 M9 6V4h6v2 M6 6l1 14h10l1-14 M10 10v6 M14 10v6',
    person: 'M12 13a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M5 21a7 7 0 0 1 14 0',
    merge: 'M5 20v-4a4 4 0 0 1 4-4h6 M15 20V4 m-4 4 4-4 4 4',
    edit: 'm4 16 11-11 4 4L8 20H4z M13.5 6.5l4 4',
    warning: 'm12 3 10 17H2z M12 8v5 M12 16v.1',
    zoom: 'M16 16l5 5 M17.5 10.5a7 7 0 1 1-14 0 7 7 0 0 1 14 0z M7.5 10.5h6 M10.5 7.5v6',
    places: 'M9 4 3 6.5v13.5L9 17.5l6 2.5 6-2.5V4l-6 2.5z M9 4v13.5 M15 6.5V20',
    pin: 'M12 21s-6.5-6-6.5-11a6.5 6.5 0 0 1 13 0c0 5-6.5 11-6.5 11z M14.5 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0z',
    memories: 'M12 3.5l2.3 4.8 5.2.7-3.8 3.7.9 5.2-4.6-2.5-4.6 2.5.9-5.2-3.8-3.7 5.2-.7z',
    fit: 'M4 9V4h5 M20 9V4h-5 M4 15v5h5 M20 15v5h-5',
  };
</script>

<svg
  aria-hidden="true"
  width={size}
  height={size}
  viewBox="0 0 24 24"
  fill="none"
  stroke="currentColor"
  stroke-width="1.65"
  stroke-linecap="round"
  stroke-linejoin="round"><path d={paths[name] || paths.photo} /></svg
>
