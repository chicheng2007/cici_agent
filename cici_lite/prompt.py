from pathlib import Path
PREAMBLE=('You are a coding assistant running inside pi, a coding agent harness. '
          'Help users inspect files, run commands, and modify code.')
TOOL_PROMPT={'bash':{'snippet':'Execute bash commands (ls, grep, find, etc.)',
                     'guidelines':['Use bash for file operations like ls, rg, find']}}
TOOL_NAMES=('bash',)
def build_rules(tool_names:list[str]|tuple[str,...])->str:
    rules=[]; seen=set()
    def add(rule:str)->None:
        rule=rule.strip()
        if rule and rule not in seen: seen.add(rule); rules.append(rule)
    if 'bash' in tool_names and not {'grep','find','ls'}&set(tool_names):
        add('Use bash for file operations like ls, rg, find')
    for name in tool_names:
        for rule in TOOL_PROMPT.get(name,{}).get('guidelines',[]): add(rule)
    add('Be concise in your responses'); add('Show file paths clearly when working with files')
    return '\n'.join(f'- {rule}' for rule in rules)
def system_prompt(workspace:Path|str,*,tool_names=TOOL_NAMES,model:str='deepseek-flash',provider:str='deepseek')->str:
    visible=[n for n in tool_names if n in TOOL_PROMPT]
    tools='\n'.join(f"- {n}: {TOOL_PROMPT[n]['snippet']}" for n in visible)
    return '\n\n'.join([PREAMBLE,f'<tools>\n{tools}\n</tools>',f'<rules>\n{build_rules(visible)}\n</rules>',
        f'<model>\nYou are powered by the model {model} (provider: {provider}).\n</model>',
        f'<cwd>\n{str(workspace).replace(chr(92),"/")}\n</cwd>'])
__all__=['system_prompt','build_rules','PREAMBLE','TOOL_NAMES']
