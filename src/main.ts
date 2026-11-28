import { mount } from 'svelte';
import App from './App.svelte';
import './tokens.css';
import './app.css';
import './components.css';
import './theme.css';
import { initialiseTheme } from './theme';
initialiseTheme();
mount(App, { target: document.getElementById('app')! });
