const extension = '@care-imaging/ohif-extension';
export default {
  id: '@care-imaging/ohif-mode',
  modeFactory: () => ({
    id: '@care-imaging/ohif-mode',
    routeName: 'viewer',
    displayName: 'CARE study workstation',
    extensions: { [extension]: '0.1.0' },
    sopClassHandlers: [],
    hangingProtocol: undefined,
    onModeEnter() {},
    onModeExit() {},
    isValidMode: () => ({ valid: true }),
    routes: [{
      path: 'viewer',
      layoutTemplate: () => ({
        id: `${extension}.layoutTemplateModule.care`,
        props: { leftPanels: [], rightPanels: [] },
      }),
    }],
  }),
};
