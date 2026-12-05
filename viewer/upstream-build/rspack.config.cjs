// Custom application build configuration over unmodified upstream OHIF sources.
// Deliberately does not use webpack.pwa.js: that config unconditionally copies
// ONNX inference binaries and emits a service worker. Neither belongs here.
const path = require('path');
const upstream = process.env.OHIF_SOURCE;
if (!upstream) throw new Error('OHIF_SOURCE must identify the pinned source checkout');
const upstreamRequire = require('module').createRequire(path.join(upstream, 'package.json'));
const rspack = upstreamRequire('@rspack/core');
const src = path.join(upstream, 'platform/app/src');
const dist = process.env.OHIF_DIST || path.join(upstream, 'platform/app/dist');
const base = require(path.join(upstream, '.webpack/webpack.base.js'));
const writePlugins = require(path.join(upstream, 'platform/app/.webpack/writePluginImportsFile.js'));

module.exports = (env, argv) => {
  writePlugins(src, dist);
  const config = base(env, argv, { SRC_DIR: src, DIST_DIR: dist });
  config.entry = { app: path.join(src, 'index.js') };
  config.output = {
    ...config.output, path: dist, clean: true,
    filename: '[name].[contenthash].js',
    publicPath: '/imaging-viewer/',
  };
  config.resolve = {
    ...config.resolve,
    alias: { ...config.resolve.alias, ...writePlugins.getPluginResolveAliases() },
    modules: ['node_modules', path.join(upstream, 'node_modules'), src],
  };
  config.plugins.push(
    new rspack.HtmlRspackPlugin({template: path.join(__dirname, 'index.html')}),
    new rspack.CssExtractRspackPlugin({filename: '[name].[contenthash].css'}),
    new rspack.CopyRspackPlugin({patterns: [{
      from: path.join(upstream, 'platform/app/public'), to: dist,
      globOptions: { ignore: ['**/config/**', '**/html-templates/**', '**/*.map'] },
    }, { from: path.join(__dirname, 'care-bootstrap.js'), to: 'care-bootstrap.js' },
    { from: path.join(__dirname, 'fonts'), to: 'fonts' },
    { from: path.join(upstream, 'LICENSE'), to: 'licenses/OHIF-MIT.txt' },
    ...['core', 'tools', 'dicom-image-loader'].map(name => ({
      from: path.join(upstream, `node_modules/@cornerstonejs/${name}/LICENSE`),
      to: `licenses/cornerstone-${name}-MIT.txt`,
    }))]}),
  );
  config.devtool = false;
  return config;
};
