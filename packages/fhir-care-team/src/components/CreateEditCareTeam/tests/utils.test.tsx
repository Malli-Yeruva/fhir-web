import nock from 'nock';
import { store } from '@opensrp/store';
import { authenticateUser } from '@onaio/session-reducer';
import { getPatientName, submitForm, getCareTeamFormFields } from '../utils';
import { ICareTeam } from '@smile-cdr/fhirts/dist/FHIR-R4/interfaces/ICareTeam';

jest.mock('fhirclient', () => {
  return jest.requireActual('fhirclient/lib/entry/browser');
});

jest.mock('@opensrp/notifications', () => ({
  __esModule: true,
  ...Object.assign({}, jest.requireActual('@opensrp/notifications')),
  sendSuccessNotification: jest.fn(),
}));

const fhirBaseURL = 'http://test.server.org';
const t = ((s: string) => s) as never;

beforeAll(() => {
  nock.disableNetConnect();
  store.dispatch(
    authenticateUser(
      true,
      { email: 'bob@example.com', name: 'Bobbie', username: 'RobertBaratheon' },
      { api_token: 'hunter2', oAuth2Data: { access_token: 'sometoken', state: 'abcde' } }
    )
  );
});

afterEach(() => {
  nock.cleanAll();
});

afterAll(() => {
  nock.enableNetConnect();
});

test('getPatientName works for undefined input', () => {
  expect(getPatientName()).toEqual('');
});

const existingCareTeam = {
  resourceType: 'CareTeam',
  id: 'team-a-careteam',
  identifier: [{ use: 'official', value: 'team-a-careteam' }],
  status: 'active',
  name: 'Care team A',
  participant: [{ member: { reference: 'Practitioner/p1', display: 'Asha One' } }],
  managingOrganization: [{ reference: 'Organization/team-a', display: 'Team A' }],
} as unknown as ICareTeam;

test('adding a practitioner keeps each member once and keeps the managing organization', async () => {
  const initialValues = getCareTeamFormFields(existingCareTeam);
  // the select reports every selected option, the existing member included
  const values = {
    ...initialValues,
    practitionerParticipants: ['Practitioner/p1', 'Practitioner/p2'],
  };
  const selectedPractitioners = [
    { value: 'Practitioner/p1', label: 'Asha One', ref: {} },
    { value: 'Practitioner/p2', label: 'Asha Two', ref: {} },
  ];

  let body: ICareTeam | undefined;
  nock(fhirBaseURL)
    .put('/CareTeam/team-a-careteam', (b: ICareTeam) => {
      body = b;
      return true;
    })
    .reply(200, {});

  // the managing organization field was not touched, so no selected organizations are passed
  await submitForm(values, initialValues, fhirBaseURL, [], selectedPractitioners as never, t);

  const members = (body?.participant ?? []).map((p) => p.member?.reference);
  expect(members).toEqual(['Practitioner/p1', 'Practitioner/p2', 'Organization/team-a']);
  expect(body?.managingOrganization).toEqual([
    { reference: 'Organization/team-a', display: 'Team A' },
  ]);
});

test('saving a care team whose stored members are duplicated writes each member once', async () => {
  const duplicated = {
    ...existingCareTeam,
    participant: [
      { member: { reference: 'Practitioner/p1', display: 'Asha One' } },
      { member: { reference: 'Practitioner/p1', display: 'Asha One' } },
    ],
  } as unknown as ICareTeam;
  const initialValues = getCareTeamFormFields(duplicated);

  let body: ICareTeam | undefined;
  nock(fhirBaseURL)
    .put('/CareTeam/team-a-careteam', (b: ICareTeam) => {
      body = b;
      return true;
    })
    .reply(200, {});

  await submitForm(initialValues, initialValues, fhirBaseURL, [], [], t);

  const members = (body?.participant ?? []).map((p) => p.member?.reference);
  expect(members).toEqual(['Practitioner/p1', 'Organization/team-a']);
});
