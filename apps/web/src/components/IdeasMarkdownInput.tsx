import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useRef,
} from "react";
import { defaultKeymap, history, historyKeymap } from "@codemirror/commands";
import { markdown } from "@codemirror/lang-markdown";
import { HighlightStyle, syntaxHighlighting } from "@codemirror/language";
import { EditorState } from "@codemirror/state";
import {
  EditorView,
  keymap,
  placeholder as cmPlaceholder,
} from "@codemirror/view";
import { tags } from "@lezer/highlight";

import { applySyntaxOp, type MarkdownSyntaxOp } from "./ideasEditorOps";

const MIN_HEIGHT = 76;

const ideasHighlight = HighlightStyle.define([
  {
    tag: [
      tags.heading1,
      tags.heading2,
      tags.heading3,
      tags.heading4,
      tags.heading5,
      tags.heading6,
    ],
    color: "#4a3ae0",
    fontWeight: "700",
  },
  { tag: tags.strong, fontWeight: "800" },
  { tag: tags.emphasis, fontStyle: "italic" },
  { tag: tags.strikethrough, textDecoration: "line-through" },
  { tag: tags.link, color: "#2563eb", textDecoration: "underline" },
  { tag: tags.url, color: "#2563eb" },
  { tag: tags.monospace, color: "#be185d" },
  { tag: tags.quote, color: "#64748b" },
  { tag: tags.processingInstruction, color: "#b45309" },
  { tag: tags.meta, color: "#77818e" },
]);

export type IdeasMarkdownInputHandle = {
  insertSyntax: (op: MarkdownSyntaxOp) => void;
};

type Props = {
  value: string;
  onChange: (value: string) => void;
  /** ⌘/Ctrl+Enter handler. */
  onSubmitShortcut?: () => void;
  /** Esc handler; when omitted Esc keeps CodeMirror's default behavior. */
  onEscape?: () => void;
  placeholder?: string;
  ariaLabel: string;
  /** Bump to focus the editor and move the caret to the end. */
  focusEndTick?: number;
};

/**
 * Markdown source editor: CodeMirror 6 in source mode with syntax
 * highlighting. The text is the raw Markdown source, never normalized.
 * Grows with its content up to half the viewport, then scrolls inside.
 */
export const IdeasMarkdownInput = forwardRef<IdeasMarkdownInputHandle, Props>(
  function IdeasMarkdownInput(
    {
      value,
      onChange,
      onSubmitShortcut,
      onEscape,
      placeholder = "",
      ariaLabel,
      focusEndTick = 0,
    },
    ref,
  ) {
    const hostRef = useRef<HTMLDivElement | null>(null);
    const viewRef = useRef<EditorView | null>(null);
    const onChangeRef = useRef(onChange);
    onChangeRef.current = onChange;
    const onSubmitRef = useRef(onSubmitShortcut);
    onSubmitRef.current = onSubmitShortcut;
    const onEscapeRef = useRef(onEscape);
    onEscapeRef.current = onEscape;

    function resize() {
      const view = viewRef.current;
      const host = hostRef.current;
      if (!view || !host) return;
      const max = Math.max(MIN_HEIGHT, Math.round(window.innerHeight * 0.5));
      const content = view.contentDOM.offsetHeight || 0;
      host.style.height = `${Math.min(Math.max(content, MIN_HEIGHT), max)}px`;
    }

    useEffect(() => {
      const host = hostRef.current;
      if (!host) return;
      const view = new EditorView({
        parent: host,
        state: EditorState.create({
          doc: value,
          extensions: [
            history(),
            keymap.of([
              {
                key: "Mod-Enter",
                run: () => {
                  onSubmitRef.current?.();
                  return true;
                },
              },
              {
                key: "Escape",
                run: () => {
                  if (!onEscapeRef.current) return false;
                  onEscapeRef.current();
                  return true;
                },
              },
              ...defaultKeymap,
              ...historyKeymap,
            ]),
            markdown(),
            EditorView.lineWrapping,
            syntaxHighlighting(ideasHighlight),
            cmPlaceholder(placeholder),
            EditorView.contentAttributes.of({
              "aria-label": ariaLabel,
              spellcheck: "false",
              autocapitalize: "off",
            }),
            EditorView.updateListener.of((update) => {
              if (update.docChanged) {
                onChangeRef.current(update.state.doc.toString());
              }
              resize();
            }),
          ],
        }),
      });
      viewRef.current = view;
      resize();
      const onResize = () => resize();
      window.addEventListener("resize", onResize);
      return () => {
        window.removeEventListener("resize", onResize);
        view.destroy();
        viewRef.current = null;
      };
      // The view is created once; prop changes flow through effects below.
    }, []);

    useEffect(() => {
      const view = viewRef.current;
      if (!view) return;
      const current = view.state.doc.toString();
      if (value === current) return;
      view.dispatch({
        changes: { from: 0, to: current.length, insert: value },
        selection: { anchor: value.length },
      });
      resize();
    }, [value]);

    // Starts at 0 so a composer that mounts mid-tick (returning from the
    // preview pane, or a transcription that landed while previewing) still
    // moves focus and caret to the end once the editor exists.
    const lastFocusTickRef = useRef(0);
    useEffect(() => {
      if (focusEndTick === lastFocusTickRef.current) return;
      lastFocusTickRef.current = focusEndTick;
      const view = viewRef.current;
      if (!view) return;
      view.dispatch({
        selection: { anchor: view.state.doc.length },
        scrollIntoView: true,
      });
      view.focus();
    }, [focusEndTick]);

    useImperativeHandle(ref, () => ({
      insertSyntax(op) {
        const view = viewRef.current;
        if (!view) return;
        const { from, to } = view.state.selection.main;
        const edit = applySyntaxOp(view.state.doc.toString(), from, to, op);
        view.dispatch({
          changes: { from: edit.from, to: edit.to, insert: edit.insert },
          selection: edit.selection,
          scrollIntoView: true,
        });
        view.focus();
      },
    }));

    return <div ref={hostRef} className="ideas-cm" />;
  },
);
