"""LaTeX 公式 -> Word 公式（OMML）。覆盖论文常用写法；遇到不认识的命令时抛出 Unsupported。"""
from __future__ import annotations

import re
from xml.sax.saxutils import escape

TOKEN = re.compile(r'\\[A-Za-z]+\*?|\\.|\s+|.', re.S)
SYMBOLS = dict(pair.split('=') for pair in (
    'alpha=α beta=β gamma=γ delta=δ epsilon=ϵ varepsilon=ε zeta=ζ eta=η theta=θ vartheta=ϑ iota=ι kappa=κ lambda=λ mu=μ nu=ν xi=ξ '
    'pi=π rho=ρ varrho=ϱ sigma=σ varsigma=ς tau=τ upsilon=υ phi=ϕ varphi=φ chi=χ psi=ψ omega=ω Gamma=Γ Delta=Δ Theta=Θ Lambda=Λ '
    'Xi=Ξ Pi=Π Sigma=Σ Upsilon=Υ Phi=Φ Psi=Ψ Omega=Ω times=× div=÷ pm=± mp=∓ cdot=⋅ ast=∗ star=⋆ circ=∘ bullet=∙ le=≤ leq=≤ ge=≥ geq=≥ '
    'leqslant=≤ geqslant=≥ ne=≠ neq=≠ approx=≈ equiv=≡ sim=∼ simeq=≃ cong=≅ propto=∝ ll=≪ gg=≫ infty=∞ partial=∂ nabla=∇ to=→ '
    'rightarrow=→ leftarrow=← leftrightarrow=↔ Rightarrow=⇒ Leftarrow=⇐ Leftrightarrow=⇔ iff=⇔ mapsto=↦ uparrow=↑ downarrow=↓ in=∈ '
    'notin=∉ ni=∋ subset=⊂ subseteq=⊆ supset=⊃ supseteq=⊇ cup=∪ cap=∩ setminus=∖ emptyset=∅ varnothing=∅ forall=∀ exists=∃ neg=¬ '
    'land=∧ wedge=∧ lor=∨ vee=∨ oplus=⊕ otimes=⊗ odot=⊙ perp=⊥ parallel=∥ mid=∣ angle=∠ dots=… ldots=… cdots=⋯ vdots=⋮ ddots=⋱ ell=ℓ '
    'hbar=ℏ Re=ℜ Im=ℑ prime=′ dagger=† top=⊤ langle=⟨ rangle=⟩ lfloor=⌊ rfloor=⌋ lceil=⌈ rceil=⌉ lvert=| rvert=| vert=| lVert=‖ '
    'rVert=‖ Vert=‖ colon=: degree=° triangle=△ square=□').split())
SYMBOLS.update({',': '\u2009', ':': '\u2005', ';': '\u2004', ' ': ' ', '\n': ' ', '!': '', 'quad': '\u2003', 'qquad': '\u2003\u2003',
                '{': '{', '}': '}', '%': '%', '&': '&', '#': '#', '$': '$', '_': '_', '|': '‖'})
LARGE = dict(sum='∑', prod='∏', coprod='∐', int='∫', iint='∬', iiint='∭', oint='∮', bigcup='⋃', bigcap='⋂', bigoplus='⨁', bigotimes='⨂')
FUNCTIONS = set('sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh log ln lg exp lim max min sup inf arg argmin argmax '
                'det dim gcd Pr limsup liminf'.split())
ACCENTS = dict(hat='\u0302', widehat='\u0302', bar='\u0304', tilde='\u0303', widetilde='\u0303', vec='\u20d7', dot='\u0307',
               ddot='\u0308', acute='\u0301', grave='\u0300', breve='\u0306', check='\u030c')
STYLES = {'mathrm': '<m:sty m:val="p"/>', 'operatorname': '<m:sty m:val="p"/>', 'mathbf': '<m:sty m:val="b"/>', 'boldsymbol': '<m:sty m:val="bi"/>',
          'bm': '<m:sty m:val="bi"/>', 'mathit': '<m:sty m:val="i"/>', 'mathsf': '<m:scr m:val="sans-serif"/>', 'mathtt': '<m:scr m:val="monospace"/>',
          'mathcal': '<m:scr m:val="script"/>', 'mathscr': '<m:scr m:val="script"/>', 'mathbb': '<m:scr m:val="double-struck"/>',
          'mathfrak': '<m:scr m:val="fraktur"/>'}
SWITCHES = {'\\rm': 'mathrm', '\\bf': 'mathbf', '\\it': 'mathit', '\\cal': 'mathcal'}  # 旧式写法，作用到所在花括号结束
TEXTS = {'text', 'textrm', 'mbox', 'textbf', 'textit'}
IGNORED = {'displaystyle', 'textstyle', 'limits', 'nolimits', 'nonumber', 'notag', 'left.', 'big', 'Big', 'bigg', 'Bigg', 'bigl', 'bigr',
           'Bigl', 'Bigr', 'biggl', 'biggr'}
MATRICES = {'matrix': ('', ''), 'pmatrix': ('(', ')'), 'bmatrix': ('[', ']'), 'vmatrix': ('|', '|'), 'Vmatrix': ('‖', '‖'), 'cases': ('{', '')}
ALIGNED = {'aligned', 'align', 'align*', 'split', 'gathered', 'equation', 'equation*'}


class Unsupported(ValueError):
    pass


def run(text: str, style: str = '') -> str:
    if not text:
        return ''
    return (f'<m:r>{f"<m:rPr>{style}</m:rPr>" if style else ""}<w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/></w:rPr>'
            f'<m:t xml:space="preserve">{escape(text)}</m:t></m:r>')


def fenced(left: str, right: str, content: str) -> str:
    return (f'<m:d><m:dPr><m:begChr m:val="{escape(left)}"/><m:endChr m:val="{escape(right)}"/></m:dPr><m:e>{content}</m:e></m:d>')


class Parser:
    def __init__(self, source: str):
        self.tokens = TOKEN.findall(source)
        self.at = 0
        self.depth = 0

    def peek(self) -> str:
        return self.tokens[self.at] if self.at < len(self.tokens) else ''

    def take(self) -> str:
        token = self.peek()
        if not token:
            raise Unsupported('公式不完整')
        self.at += 1
        return token

    def space(self) -> None:
        while self.peek().isspace():
            self.at += 1

    def raw(self) -> str:
        """花括号中的原文。"""
        self.space()
        if self.peek() != '{':
            return self.take()
        self.take()
        depth, text = 1, ''
        while True:
            token = self.take()
            depth += (token == '{') - (token == '}')
            if not depth:
                return text
            text += token

    def argument(self, style: str = '') -> str:
        self.space()
        if self.peek() == '{':
            self.take()
            content = self.sequence({'}'}, style)
            self.take()
            return content
        return self.atom(style)

    def sequence(self, stops: set[str], style: str = '') -> str:
        self.depth += 1
        if self.depth > 40:
            raise Unsupported('公式嵌套过深')
        parts = []
        while self.peek() not in stops:
            if not self.peek():
                raise Unsupported('公式不完整')
            if self.peek().isspace():
                self.take()
                continue
            if self.peek() in SWITCHES:
                style = STYLES[SWITCHES[self.take()]]
                continue
            parts.append(self.item(style))
        self.depth -= 1
        return ''.join(parts)

    def delimiter(self) -> str:
        self.space()
        token = self.take()
        if token == '.':
            return ''
        return SYMBOLS.get(token[1:], token) if token.startswith('\\') else token

    def scripts(self, style: str) -> tuple[str, str]:
        below = above = ''
        while True:
            self.space()
            if self.peek() == '_' and not below:
                self.take()
                below = self.argument(style)
            elif self.peek() == '^' and not above:
                self.take()
                above = self.argument(style)
            elif self.peek() == "'" and not above:
                while self.peek() == "'":
                    self.take()
                    above += run('′')
            elif self.peek() in ('\\limits', '\\nolimits'):
                self.take()
            else:
                return below, above

    def item(self, style: str = '') -> str:
        name = self.peek()[1:] if self.peek().startswith('\\') else ''
        if name in LARGE:
            self.take()
            below, above = self.scripts(style)
            self.space()
            content = self.item(style) if self.peek() and self.peek() not in ('}', '&', '\\\\', '\\right', '\\end', '=', '+', '-') else ''
            hidden = ('' if below else '<m:subHide m:val="1"/>') + ('' if above else '<m:supHide m:val="1"/>')
            place = 'subSup' if 'int' in name else 'undOvr'
            return (f'<m:nary><m:naryPr><m:chr m:val="{LARGE[name]}"/><m:limLoc m:val="{place}"/>{hidden}</m:naryPr>'
                    f'<m:sub>{below}</m:sub><m:sup>{above}</m:sup><m:e>{content}</m:e></m:nary>')
        base = self.atom(style)
        below, above = self.scripts(style)
        if name in ('lim', 'max', 'min', 'sup', 'inf', 'argmin', 'argmax') and below and not above:
            return f'<m:limLow><m:e>{base}</m:e><m:lim>{below}</m:lim></m:limLow>'
        if below and above:
            return f'<m:sSubSup><m:e>{base}</m:e><m:sub>{below}</m:sub><m:sup>{above}</m:sup></m:sSubSup>'
        if below:
            return f'<m:sSub><m:e>{base}</m:e><m:sub>{below}</m:sub></m:sSub>'
        if above:
            return f'<m:sSup><m:e>{base}</m:e><m:sup>{above}</m:sup></m:sSup>'
        return base

    def atom(self, style: str = '') -> str:
        self.space()
        token = self.peek()
        if token == '{':
            return self.argument(style)
        if token in ('}', '&', '^', '_', ''):
            if token in ('^', '_'):
                return ''
            raise Unsupported('公式结构无法识别')
        self.take()
        if not token.startswith('\\'):
            while re.fullmatch(r'[\d.]', token[-1]) and re.fullmatch(r'[\d.]', self.peek() or '-'):
                token += self.take()
            return run({'-': '−', '*': '∗'}.get(token, token), style)
        name = token[1:]
        if name in SYMBOLS:
            return run(SYMBOLS[name], style)
        if name in FUNCTIONS:
            return run(name, '<m:sty m:val="p"/>')
        if name in IGNORED:
            return ''
        if name in ('frac', 'dfrac', 'tfrac'):
            return f'<m:f><m:num>{self.argument(style)}</m:num><m:den>{self.argument(style)}</m:den></m:f>'
        if name == 'sqrt':
            degree = ''
            self.space()
            if self.peek() == '[':
                self.take()
                degree = self.sequence({']'}, style)
                self.take()
            hidden = '' if degree else '<m:radPr><m:degHide m:val="1"/></m:radPr>'
            return f'<m:rad>{hidden}<m:deg>{degree}</m:deg><m:e>{self.argument(style)}</m:e></m:rad>'
        if name in ACCENTS:
            return f'<m:acc><m:accPr><m:chr m:val="{ACCENTS[name]}"/></m:accPr><m:e>{self.argument(style)}</m:e></m:acc>'
        if name in ('overline', 'underline'):
            place = 'top' if name == 'overline' else 'bot'
            return f'<m:bar><m:barPr><m:pos m:val="{place}"/></m:barPr><m:e>{self.argument(style)}</m:e></m:bar>'
        if name.rstrip('*') in STYLES:
            return self.argument(STYLES[name.rstrip('*')])
        if name in TEXTS:
            return run(self.raw(), '<m:nor/>')
        if name == 'left':
            left = self.delimiter()
            content = self.sequence({'\\right'}, style)
            self.take()
            return fenced(left, self.delimiter(), content)
        if name == 'begin':
            return self.environment(self.raw(), style)
        raise Unsupported(f'暂不支持 \\{name}')

    def environment(self, name: str, style: str) -> str:
        if name not in MATRICES and name not in ALIGNED:
            raise Unsupported(f'暂不支持 {name} 环境')
        rows, cells = [], []
        while True:
            cells.append(self.sequence({'&', '\\\\', '\\end'}, style))
            token = self.take()
            if token == '&':
                continue
            rows.append(cells)
            cells = []
            if token == '\\end':
                self.raw()
                break
        if rows and not any(rows[-1]):
            rows.pop()
        if name in ALIGNED:
            return '<m:eqArr>' + ''.join(f'<m:e>{"".join(row)}</m:e>' for row in rows) + '</m:eqArr>'
        width = max(map(len, rows), default=1)
        grid = '<m:m>' + ''.join('<m:mr>' + ''.join(f'<m:e>{cell}</m:e>' for cell in row + [''] * (width - len(row))) + '</m:mr>' for row in rows) + '</m:m>'
        left, right = MATRICES[name]
        return fenced(left, right, grid) if left or right else grid


def omml(source: str) -> str:
    """返回 m:oMath 的内容。"""
    parser = Parser(source.strip())
    content = parser.sequence({''}) if parser.tokens else ''
    if not content:
        raise Unsupported('公式为空')
    return content
